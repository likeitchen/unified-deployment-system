import os
import sys
import yaml
import argparse
from jinja2 import Template
import base64
import copy

class NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True

# Configuration
SERVER_IP = "10.2.24.5"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
TEMPLATE_DIR = os.path.join(PROJECT_ROOT, 'templates')
# Production paths
# For local testing, you may temporarily set these to BASE_DIR and BASE_DIR/res
OUTPUT_RES_DIR = "/usr/share/nginx/html/res"
OUTPUT_TFTP_DIR = "/var/lib/tftpboot"

# Network Profiles for different hardware models
NETWORK_PROFILES = {
    'idc1-4090-g12': {
        'ethernets': ['ens111f0np0', 'ens111f1np1', 'ens121f0np0', 'ens121f1np1'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens111f0np0', 'ens121f0np0'],
                'parameters': {
                    'mode': '802.3ad',
                    'lacp-rate': 'fast',
                    'mii-monitor-interval': 100,
                    'transmit-hash-policy': 'layer3+4'
                }
            }
        }
    },
    'idc1-4090-g13': {
        'ethernets': ['ens13f0np0', 'ens49f0np0'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens13f0np0', 'ens49f0np0'],
                'parameters': {
                     'mode': '802.3ad',
                     'lacp-rate': 'fast',
                     'transmit-hash-policy': 'layer3+4'
                }
            }
        }
    },
    'idc1-a100': {
        'ethernets': ['ens81f0np0', 'ens81f1np1'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens81f0np0', 'ens81f1np1'],
                'parameters': {
                     'mode': '802.3ad',
                     'lacp-rate': 'fast',
                     'mii-monitor-interval': 100,
                     'transmit-hash-policy': 'layer3+4'
                }
            }
        }
    },
    'idc2-4090': {
        'ethernets': ['ens17f0np0', 'ens20f0np0', 'ens17f1np1', 'ens20f1np1'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens17f0np0', 'ens20f0np0'],
                'parameters': {
                     'mode': '802.3ad',
                     'lacp-rate': 'fast',
                     'mii-monitor-interval': 100,
                     'transmit-hash-policy': 'layer3+4'
                }
            },
            'bond1': {
                'interfaces': ['ens17f1np1', 'ens20f1np1'],
                'parameters': {
                     'mode': '802.3ad',
                     'lacp-rate': 'fast',
                     'mii-monitor-interval': 100,
                     'transmit-hash-policy': 'layer3+4'
                }
            }
        }
    }
}

DEFAULT_NAMESERVERS = ["223.5.5.5", "223.6.6.6"]

# ISO 镜像映射表
# 维护 OS 版本 (version) 与 ISO 文件名 (iso_name) 的对应关系
# 避免在 nodes.yaml 中重复填写冗长的 ISO 文件名
ISO_MAPPING = {
    'ubuntu20046': 'ubuntu-20.04.6-live-server-amd64.iso',
    'ubuntu22044': 'ubuntu-22.04.4-live-server-amd64.iso',
    'ubuntu22045': 'ubuntu-22.04.5-live-server-amd64.iso',
    'ubuntu24043': 'ubuntu-24.04.3-live-server-amd64.iso'
}

def ensure_dir(path):
    if not os.path.exists(path):
        os.makedirs(path)

def generate_network_yaml(network_config):
    netplan = {
        'network': {
            'version': 2,
            'ethernets': {},
            'bonds': {}
        }
    }
    
    extra_ethernets = network_config.get('ethernets')
    if isinstance(extra_ethernets, dict):
        for iface, cfg in extra_ethernets.items():
            netplan['network']['ethernets'][iface] = cfg
    
    for bond_name, bond_data in network_config.items():
        # Skip non-bond keys
        if bond_name in ('ethernets', 'installer_iface'):
            continue
        # Only process dict-like bond entries
        if not isinstance(bond_data, dict):
            continue
        if not bond_data.get('enabled', False):
            continue
            
        interfaces = bond_data.get('interfaces', [])
        for iface in interfaces:
            if iface not in netplan['network']['ethernets']:
                netplan['network']['ethernets'][iface] = {}
            
        bond_def = {
            'interfaces': interfaces,
            'parameters': bond_data.get('parameters', {
                'mode': '802.3ad',
                'lacp-rate': 'fast',
                'mii-monitor-interval': 100,
                'transmit-hash-policy': 'layer3+4'
            })
        }
        
        if bond_data.get('ip'):
            cidr = bond_data['ip']
            if bond_data.get('netmask'):
                mask_map = {
                    '255.255.255.0': 24,
                    '255.255.255.240': 28,
                    '255.255.255.192': 26,
                    '255.255.255.128': 25,
                    '255.255.255.224': 27,
                    '255.255.255.248': 29,
                    '255.255.255.252': 30,
                    '255.255.0.0': 16,
                }
                prefix = mask_map.get(bond_data['netmask'], 24)
                bond_def['addresses'] = [f"{bond_data['ip']}/{prefix}"]
            else:
                bond_def['addresses'] = [bond_data['ip']]
                
        if bond_data.get('nameservers'):
            bond_def['nameservers'] = {
                'addresses': bond_data['nameservers'],
                'search': []
            }
            
        if bond_data.get('routes'):
            bond_def['routes'] = bond_def.get('routes', [])
            for route in bond_data['routes']:
                bond_def['routes'].append(route)
        
        if bond_data.get('gateway'):
            bond_def['routes'] = bond_def.get('routes', [])
            bond_def['routes'].append({
                'to': 'default',
                'via': bond_data['gateway'],
                'metric': 100
            })
            
        # Auto-generate routing policy for non-primary bonds (e.g. bond1)
        # This ensures return traffic uses the correct interface
        if bond_name != 'bond0' and bond_data.get('ip'):
            ip_addr = bond_data['ip'].split('/')[0]
            bond_def['routing-policy'] = [{'from': ip_addr}]

        if bond_data.get('routing-policy'):
            bond_def['routing-policy'] = bond_data['routing-policy']

        netplan['network']['bonds'][bond_name] = bond_def
        
    return yaml.dump(netplan, Dumper=NoAliasDumper, default_flow_style=False)

def infer_storage_layout(hostname):
    """
    Infer storage layout based on hostname naming convention.
    Patterns:
    - XJ-DC1-A100-xxx  -> phase1-a100 (sda + nvme0..3)
    - XJ-DC1-R4090-xxx -> phase1-4090 (sda + sdb)
    - XJ-DC2-R4090-xxx -> phase2-4090 (sda + nvme0..1)
    """
    h = hostname.upper()
    
    if 'DC1' in h:
        if 'A100' in h:
            return 'phase1-a100'
        elif 'R4090' in h:
            return 'phase1-4090'
    elif 'DC2' in h:
        if 'R4090' in h:
            return 'phase2-4090'
            
    # Default fallback
    print(f"Warning: Could not infer storage layout from hostname '{hostname}'. Defaulting to 'phase2-4090'.")
    return 'phase2-4090'

def infer_network_profile(hostname, variant=None):
    """
    Infer network profile key from hostname and optional variant.
    """
    h = hostname.upper()
    
    # IDC2 Logic (Dual Bond)
    if 'DC2' in h and '4090' in h:
        return 'idc2-4090'
        
    # IDC1 Logic (Single Bond)
    if 'DC1' in h:
        if 'A100' in h:
            return 'idc1-a100'
        if 'R4090' in h:
            # Ambiguous case: G12 vs G13
            # Default to G13 (more common), use variant='g12' for G12
            if variant and str(variant).lower() == 'g12':
                return 'idc1-4090-g12'
            return 'idc1-4090-g13'
            
    return None

def apply_network_profile(node):
    """
    Hydrate node network config based on model profile.
    Supports flattened config (ip/netmask/gateway in root) and auto-DNS.
    """
    # 1. Infer Model if not present
    model = node.get('model')
    if not model:
        # Try to infer from hostname
        # Check for 'variant' in node config to help disambiguate (e.g. for IDC1 4090)
        variant = node.get('variant')
        model = infer_network_profile(node['hostname'], variant)
        if model:
            print(f"DEBUG: Inferred network model '{model}' for {node['hostname']}")
            node['model'] = model
            
    if not model or model not in NETWORK_PROFILES:
        return

    # Use deepcopy to avoid polluting the global profile when modifying for specific nodes (e.g. G12 adaptation)
    profile = copy.deepcopy(NETWORK_PROFILES[model])

    # [网卡名称适配逻辑]
    # 用户反馈：不同机型在不同内核/OS版本下网卡名称存在差异 (是否带 npX 后缀)。
    # 统一策略：Profile 中定义为带后缀的新式命名 (Future-proof)，针对旧 OS/内核进行剥离。
    
    should_strip = False
    os_version = node['os'].get('version', '')
    
    if model == 'idc1-4090-g12':
        # G12: Ubuntu 20.04 (Kernel 5.4) 不带后缀; 22.04 (Kernel 5.15) 及以上带后缀
        if os_version.startswith('ubuntu20'):
             should_strip = True
             
    elif model == 'idc2-4090':
        # DC2: Ubuntu 22.04 (Kernel 5.15) 不带后缀; 24.04 (Kernel 6.x) 带后缀
        if not os_version.startswith('ubuntu24'):
             should_strip = True
             
    if should_strip:
        print(f"DEBUG: Detected legacy naming scenario for {model} on {os_version}. Stripping 'np' suffixes.")
        
        def strip_np(name):
            # 替换 np0, np1 为空字符串
            return name.replace('np0', '').replace('np1', '')
        
        # 1. Update ethernets list
        if 'ethernets' in profile:
            profile['ethernets'] = [strip_np(e) for e in profile['ethernets']]
            
        # 2. Update bonds interfaces
        if 'bonds' in profile:
            for b_val in profile['bonds'].values():
                if 'interfaces' in b_val:
                    b_val['interfaces'] = [strip_np(i) for i in b_val['interfaces']]

    net_config = node.setdefault('network', {})

    # 2. Handle Flattened Config (Move IP/Netmask/Gateway to bond0)
    # If user provides ip/netmask/gateway at network level, assume it's for the primary bond (bond0)
    flat_keys = ['ip', 'netmask', 'gateway']
    if any(k in net_config for k in flat_keys):
        if 'bond0' not in net_config:
            net_config['bond0'] = {'enabled': True}
        
        # Move keys
        for k in flat_keys:
            if k in net_config:
                net_config['bond0'][k] = net_config.pop(k)

    # 3. Merge Ethernets
    if 'ethernets' not in net_config:
        net_config['ethernets'] = {}
    
    for iface in profile.get('ethernets', []):
        if iface not in net_config['ethernets']:
            net_config['ethernets'][iface] = {}

    # 4. Merge Bonds
    for bond_name, bond_profile in profile.get('bonds', {}).items():
        # Ensure bond exists in node config if not present (to carry interfaces/params)
        # If user didn't define it, we assume enabled=True because the profile dictates it.
        if bond_name not in net_config:
            # Special case: bond1 in IDC2 might be optional or unconfigured?
            # User said "IDC2 is bond0+bond1", implying it should be present.
            # We enable it. If no IP is provided, it will just be a bond without IP (L2).
            # Update: If it's IDC2 (or any dual bond profile), we want to respect explicit user config if possible.
            # But if missing entirely, we default to enabled so interfaces get attached.
            net_config[bond_name] = {'enabled': True}
            
        bond_config = net_config[bond_name]
        
        # Ensure enabled defaults to True if not specified (since it's in the profile)
        if 'enabled' not in bond_config:
            bond_config['enabled'] = True
        
        # Merge Interfaces (Profile is authority)
        bond_config['interfaces'] = bond_profile['interfaces']
        
        # Merge Parameters (Profile is default)
        if 'parameters' not in bond_config:
            bond_config['parameters'] = bond_profile.get('parameters', {})

        # Merge Routes (Profile is default injection)
        if 'routes' in bond_profile:
             user_routes = bond_config.get('routes', [])
             # Combine user routes and profile routes
             bond_config['routes'] = user_routes + bond_profile['routes']

        # 5. Auto-inject DNS (Global Default)
        # Only inject if IP is configured (implies L3 usage) and nameservers missing
        if 'ip' in bond_config and 'nameservers' not in bond_config:
             bond_config['nameservers'] = DEFAULT_NAMESERVERS

def generate_min_network_yaml(iface_name: str):
    netplan = {
        'network': {
            'version': 2,
            'ethernets': {
                iface_name: {
                    'dhcp4': True
                }
            }
        }
    }
    return yaml.dump(netplan, default_flow_style=False)

def generate_user_data(node, output_path):
    # Apply network profile to hydrate interfaces and bonds
    apply_network_profile(node)

    with open(os.path.join(TEMPLATE_DIR, 'user-data.template'), 'r', encoding='utf-8') as f:
        template_content = f.read()
        
    template = Template(template_content)
    
    # Prepare context
    ctx = node.copy()
    ctx['HOSTNAME'] = node['hostname']
    # Process password for root (plaintext used by chpasswd) and optionally hash
    raw_password = node['os']['root_password']
    ctx['ROOT_PASSWORD_TEXT'] = raw_password
    
    # chpasswd rendering options
    ctx['CHPASSWD_STYLE'] = node['os'].get('chpasswd_style', 'list') # Default to standard 'list' format
    ctx['CHPASSWD_EXPIRE'] = str(node['os'].get('chpasswd_expire', False)).lower()
    ctx['CHPASSWD_ENCRYPTED'] = str(node['os'].get('chpasswd_encrypted', False)).lower()

    ctx['ROOT_FSTYPE'] = node['os']['filesystem']
    
    # Map os.type to autoinstall source.id
    # Valid values: 'minimal' -> 'ubuntu-server-minimal', 'server' -> 'ubuntu-server'
    os_type = node['os'].get('type', 'server').lower()
    
    if os_type == 'minimal':
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server-minimal'
    elif os_type == 'server':
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server'
    else:
        # Fallback or error? For safety, default to server but log warning
        print(f"Warning: Unknown os.type '{os_type}' for {node['hostname']}. Defaulting to 'ubuntu-server'.")
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server'

    ctx['NVIDIA_VERSION'] = node['gpu']['nvidia_version']
    ctx['CUDA_VERSION'] = node['gpu']['cuda_version']
    
    # NVLink Logic: Explicit Config > Inference > Default
    # Best Practice: Convention over Configuration
    if 'nvlink' in node.get('gpu', {}):
        # Allow explicit override in nodes.yaml
        nvlink_val = node['gpu']['nvlink']
        source = "explicit config"
    else:
        # Inference based on hostname
        h = node['hostname'].upper()
        if 'A100' in h:
            nvlink_val = True
            source = "inferred (A100)"
        elif '4090' in h:
            nvlink_val = False
            source = "inferred (4090)"
        else:
            nvlink_val = False
            source = "default fallback"
            
    ctx['NVLINK'] = str(nvlink_val).lower()
    
    # Debug NVLINK value
    print(f"DEBUG: Node {node['hostname']} NVLINK value: {ctx['NVLINK']} (Source: {source})")

    # Generate Storage Config
    # layout_type = node.get('storage_layout', 'phase2-4090')
    layout_type = infer_storage_layout(node['hostname'])
    print(f"DEBUG: Node {node['hostname']} storage layout: {layout_type}")
    ctx['STORAGE_LAYOUT'] = layout_type
    
    # Installer-phase minimal network: choose installer_iface or fallback
    installer_iface = node['network'].get('installer_iface')
    if not installer_iface:
        # Fallback: first bond0 interface if available, else first declared ethernet, else 'eth0'
        if 'bond0' in node['network'] and node['network']['bond0'].get('interfaces'):
            installer_iface = node['network']['bond0']['interfaces'][0]
        else:
            eths = node['network'].get('ethernets', {})
            installer_iface = next(iter(eths.keys()), 'eth0')
    raw_min_yaml = generate_min_network_yaml(installer_iface)
    lines = raw_min_yaml.splitlines()
    indented_lines = ['  ' + line for line in lines]
    ctx['INSTALLER_NETWORK_CONFIG'] = '\n'.join(indented_lines)
    
    # Full netplan to write into target as 00-installer-config.yaml
    final_yaml = generate_network_yaml(node['network'])
    ctx['FINAL_NETPLAN_YAML'] = final_yaml
    ctx['FINAL_NETPLAN_YAML_BASE64'] = base64.b64encode(final_yaml.encode('utf-8')).decode('utf-8')
    ctx['SERVER_IP'] = SERVER_IP
    
    rendered = template.render(ctx)
    
    ensure_dir(os.path.dirname(output_path))
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(rendered)
    print(f"Generated user-data: {output_path}")

def generate_grub_cfg(nodes, output_path):
    with open(os.path.join(TEMPLATE_DIR, 'grub.header'), 'r', encoding='utf-8') as f:
        header = f.read()
        
    with open(os.path.join(TEMPLATE_DIR, 'grub.footer'), 'r', encoding='utf-8') as f:
        footer = f.read()
        
    def sanitize_url(s):
        return s.replace('`', '').replace('"', '').replace("'", '').strip()
        
    entries = []
    for node in nodes:
        mac = node['mac']
        hostname = node['hostname']
        version = node['os']['version'] # e.g. ubuntu22044
        iso_name = node['os'].get('iso_name')
        if not iso_name:
            iso_name = ISO_MAPPING.get(version, f"{version}.iso")
        
        # Determine path to user-data
        # Calculate relative path from web root to support custom OUTPUT_RES_DIR
        # Default web root: /usr/share/nginx/html
        # 动态计算 User-Data 的 URL 路径
        # 逻辑：根据用户指定的 --output-res-dir 参数，计算其相对于 Nginx 根目录的相对路径
        # 目的：支持多期项目（如 /res/cxn 和 /res）共存，确保 Autoinstall 能准确找到配置文件
        web_root = '/usr/share/nginx/html'
        
        # Normalize paths for comparison (handle potential trailing slashes)
        # We use string replacement to handle potential cross-platform execution issues
        # if the script is run on Windows but using Linux paths (though unlikely for this use case)
        # But best to rely on os.path logic assuming script runs on the target machine.
        
        try:
            # We use os.path.relpath to find the path relative to web root
            # This assumes OUTPUT_RES_DIR is a subdirectory of web_root
            rel_path = os.path.relpath(OUTPUT_RES_DIR, web_root)
            
            # If rel_path starts with '..', it means it's not inside web_root
            if rel_path.startswith('..'):
                # Fallback to default if outside web root
                url_prefix = "res/nodes" 
                print(f"Warning: OUTPUT_RES_DIR ({OUTPUT_RES_DIR}) is not under {web_root}. defaulting to /res/nodes/")
            else:
                url_prefix = rel_path.replace(os.sep, '/')
        except ValueError:
            # Handle cases where paths are on different drives (Windows)
            url_prefix = "res/nodes"

        mac_folder = mac.replace(':', '-')
        
        # Construct dynamic URL
        # Ensure url_prefix doesn't have leading slash for join, but we are constructing URL string
        # format: http://IP/rel_path/nodes/mac_folder/
        
        # Clean up url_prefix to ensure it's valid for URL
        if url_prefix == '.':
            url_prefix = ''
            
        full_url_path = f"{url_prefix}/nodes/{mac_folder}/"
        # Remove double slashes just in case
        full_url_path = full_url_path.replace('//', '/')
        if full_url_path.startswith('/'):
            full_url_path = full_url_path[1:]
            
        user_data_url = sanitize_url(f"http://{SERVER_IP}/{full_url_path}")
        iso_url = sanitize_url(f"http://{SERVER_IP}/{iso_name}")
        
        print(f"DEBUG: Mapping User-Data URL for {hostname}:")
        print(f"  - Output Dir: {OUTPUT_RES_DIR}")
        print(f"  - Web Root:   {web_root}")
        print(f"  - Rel Path:   {url_prefix}")
        print(f"  - Final URL:  {user_data_url}")

        entry = f"""
menuentry "Install {hostname} ({mac})" {{
    set gfxpayload=keep
    linux {version}/vmlinuz root=/dev/ram0 ip=dhcp url={iso_url} autoinstall ds=nocloud-net\\;s={user_data_url}
    initrd {version}/initrd
}}
"""
        entries.append(entry)
        
    ensure_dir(os.path.dirname(output_path))
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(header)
        f.write('\n'.join(entries))
        f.write(footer)
    print(f"Generated grub.cfg: {output_path}")

def main():
    parser = argparse.ArgumentParser(description='PXE Config Generator')
    parser.add_argument('--mac', help='Filter by MAC address')
    parser.add_argument('--output-res-dir', help='Override output res directory')
    parser.add_argument('--output-tftp-dir', help='Override output tftp directory')
    parser.add_argument('--server-ip', help='Override server IP for URLs')
    args = parser.parse_args()
    
    global OUTPUT_RES_DIR, OUTPUT_TFTP_DIR, SERVER_IP
    if args.output_res_dir:
        OUTPUT_RES_DIR = args.output_res_dir
    if args.output_tftp_dir:
        OUTPUT_TFTP_DIR = args.output_tftp_dir
    if args.server_ip:
        SERVER_IP = args.server_ip
    
    nodes_path = os.path.join(PROJECT_ROOT, 'conf', 'nodes.yaml')
    if not os.path.exists(nodes_path):
        nodes_path = os.path.join(PROJECT_ROOT, 'nodes.yaml')

    with open(nodes_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
        
    nodes = data.get('nodes', [])
    
    if args.mac:
        target_node = next((n for n in nodes if n['mac'] == args.mac), None)
        if not target_node:
            print(f"Node with MAC {args.mac} not found in nodes.yaml")
            sys.exit(1)
        # If filtering by MAC, we still might want to generate user-data for it
        # And maybe update grub.cfg to default to it?
        # For now, let's just regenerate everything to be safe, or just that one?
        # User said "temporary brush a copy".
        # Let's generate user-data for the target, and a grub.cfg with ONLY that target (plus static).
        nodes = [target_node]
        
    for node in nodes:
        # Generate user-data
        mac = node['mac']
        # Sanitize MAC for path (Windows friendly and URL friendly)
        mac_folder = mac.replace(':', '-')
        
        # I will use .../res/nodes/<mac_folder>/user-data
        output_path = os.path.join(OUTPUT_RES_DIR, 'nodes', mac_folder, 'user-data')
        generate_user_data(node, output_path)
        
        # Also create empty meta-data
        with open(os.path.join(os.path.dirname(output_path), 'meta-data'), 'w', encoding='utf-8') as f:
            f.write(f"instance-id: {mac}\nlocal-hostname: {node['hostname']}")

        # [优化] 生成空的 vendor-data 以消除 Autoinstall 过程中的 404 等待
        # Cloud-init 会尝试获取 vendor-data，如果 404 会多次重试导致卡顿
        with open(os.path.join(os.path.dirname(output_path), 'vendor-data'), 'w', encoding='utf-8') as f:
            f.write("#cloud-config\n{}")

    # Generate grub.cfg
    grub_path = os.path.join(OUTPUT_TFTP_DIR, 'grub.cfg')
    generate_grub_cfg(nodes, grub_path)

if __name__ == "__main__":
    main()
