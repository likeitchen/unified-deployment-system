import os
import sys
import yaml
import argparse
from jinja2 import Template
import base64

# Configuration
SERVER_IP = "10.2.24.5"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
TEMPLATE_DIR = os.path.join(PROJECT_ROOT, 'templates')
# Production paths
# For local testing, you may temporarily set these to BASE_DIR and BASE_DIR/res
OUTPUT_RES_DIR = "/usr/share/nginx/html/res"
OUTPUT_TFTP_DIR = "/var/lib/tftpboot"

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
            'parameters': {
                'mode': '802.3ad',
                'lacp-rate': 'fast',
                'mii-monitor-interval': 100,
                'transmit-hash-policy': 'layer3+4'
            }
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
            
        netplan['network']['bonds'][bond_name] = bond_def
        
    return yaml.dump(netplan, default_flow_style=False)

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
        iso_name = node['os'].get('iso_name', f"{version}.iso")
        
        # Determine path to user-data
        # We assume it's hosted at /res/nodes/<mac-with-dashes>/
        mac_folder = mac.replace(':', '-')
        user_data_url = sanitize_url(f"http://{SERVER_IP}/res/nodes/{mac_folder}/")
        iso_url = sanitize_url(f"http://{SERVER_IP}/{iso_name}")
        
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

    # Generate grub.cfg
    grub_path = os.path.join(OUTPUT_TFTP_DIR, 'grub.cfg')
    generate_grub_cfg(nodes, grub_path)

if __name__ == "__main__":
    main()
