import os
import sys
import yaml
import argparse
from jinja2 import Template
import base64
import copy
import re

class NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True

# 基础配置
SERVER_IP = "10.2.24.5"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
TEMPLATE_DIR = os.path.join(PROJECT_ROOT, 'templates')

# 生产环境路径
# 本地测试时，可临时将其设置为 BASE_DIR 和 BASE_DIR/res
OUTPUT_RES_DIR = "/usr/share/nginx/html/res"
OUTPUT_TFTP_DIR = "/var/lib/tftpboot"

# 不同硬件机型的网络配置文件 (Profiles)
NETWORK_PROFILES = {
    'idc1-4090-g12': {
        'ethernets': ['ens111f0np0', 'ens111f1np0', 'ens121f0np0', 'ens121f1np0'],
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
        'ethernets': ['ens81f0np0', 'ens81f1np0'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens81f0np0', 'ens81f1np0'],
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
        'ethernets': ['ens17f0', 'ens20f0', 'ens17f1', 'ens20f1'],
        'bonds': {
            'bond0': {
                'interfaces': ['ens17f0', 'ens20f0'],
                'parameters': {
                     'mode': '802.3ad',
                     'lacp-rate': 'fast',
                     'mii-monitor-interval': 100,
                     'transmit-hash-policy': 'layer3+4'
                }
            },
            'bond1': {
                'interfaces': ['ens17f1', 'ens20f1'],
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
        # 跳过非 bond 键
        if bond_name in ('ethernets', 'installer_iface'):
            continue
        # 仅处理字典类型的 bond 条目
        if not isinstance(bond_data, dict):
            continue
        if not bond_data.get('enabled', False):
            continue
            
        interfaces = bond_data.get('interfaces', [])
        for iface in interfaces:
            # 自动生成 match/set-name 规则以兼容 npX 后缀
            if iface not in netplan['network']['ethernets']:
                netplan['network']['ethernets'][iface] = {
                    'match': {'name': f"{iface}*"},
                    'set-name': iface
                }
            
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
            
        # 为非主 bond (如 bond1) 自动生成路由策略
        # 确保回程流量使用正确的接口
        if bond_name != 'bond0' and bond_data.get('ip'):
            ip_addr = bond_data['ip'].split('/')[0]
            bond_def['routing-policy'] = [{'from': ip_addr}]

        if bond_data.get('routing-policy'):
            bond_def['routing-policy'] = bond_data['routing-policy']

        netplan['network']['bonds'][bond_name] = bond_def
        
    return yaml.dump(netplan, Dumper=NoAliasDumper, default_flow_style=False)

def infer_storage_layout(hostname):
    """
    基于主机名命名约定推断存储布局。
    模式:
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
            
    # 默认回退策略
    print(f"Warning: Could not infer storage layout from hostname '{hostname}'. Defaulting to 'phase2-4090'.")
    return 'phase2-4090'

def infer_network_profile(hostname, variant=None):
    """
    根据主机名和可选变体推断网络 Profile 键值。
    """
    h = hostname.upper()
    
    # IDC2 逻辑 (双 Bond)
    if 'DC2' in h and '4090' in h:
        return 'idc2-4090'
        
    # IDC1 逻辑 (单 Bond)
    if 'DC1' in h:
        if 'A100' in h:
            return 'idc1-a100'
        if 'R4090' in h:
            # 歧义情况: G12 vs G13
            # 默认为 G13 (更常见)，使用 variant='g12' 指定 G12
            if variant and str(variant).lower() == 'g12':
                return 'idc1-4090-g12'
            return 'idc1-4090-g13'
            
    return None

def apply_network_profile(node):
    """
    根据机型 Profile 填充节点网络配置。
    支持扁平化配置 (根级别的 ip/netmask/gateway) 和自动 DNS。
    """
    # 1. 如果未指定，推断机型
    model = node.get('model')
    if not model:
        # 尝试从主机名推断
        # 检查节点配置中的 'variant' 以消除歧义 (例如 IDC1 4090)
        variant = node.get('variant')
        model = infer_network_profile(node['hostname'], variant)
        if model:
            print(f"DEBUG: Inferred network model '{model}' for {node['hostname']}")
            node['model'] = model
            
    if not model or model not in NETWORK_PROFILES:
        return

    # 使用 deepcopy 避免修改特定节点 (如 G12 适配) 时污染全局 Profile
    profile = copy.deepcopy(NETWORK_PROFILES[model])

    # [网卡名称适配逻辑]
    # 用户反馈：不同机型在不同内核/OS版本下网卡名称存在差异 (是否带 npX 后缀)。
    # 策略控制：通过 network_unified_naming 变量控制 (Default: True)。
    # True:  强制使用短名称 (ens17f0)，自动注入 match: ens17f0* 规则，屏蔽 npX 差异。
    # False: 严格遵循 Profile 定义的名称 (通常为硬件原生名称，如 ens111f0np0)。
    unified_naming = node.get('network_unified_naming', True)

    if unified_naming:
        # [预处理 Profile] 转换为统一短名称模式
        # 遍历 ethernets 和 bonds，将所有带 npX 的名称剥离后缀
        new_ethernets = []
        for iface in profile.get('ethernets', []):
            short_name = re.sub(r'np\d+$', '', iface)
            if short_name not in new_ethernets:
                new_ethernets.append(short_name)
        profile['ethernets'] = new_ethernets

        for bond_name, bond_data in profile.get('bonds', {}).items():
            new_interfaces = []
            for iface in bond_data.get('interfaces', []):
                short_name = re.sub(r'np\d+$', '', iface)
                new_interfaces.append(short_name)
            bond_data['interfaces'] = new_interfaces

    net_config = node.setdefault('network', {})

    # 2. 处理扁平化配置 (将 IP/Netmask/Gateway 移动到 bond0)
    # 如果用户在网络级别提供 ip/netmask/gateway，假设它是用于主 bond (bond0)
    flat_keys = ['ip', 'netmask', 'gateway']
    if any(k in net_config for k in flat_keys):
        if 'bond0' not in net_config:
            net_config['bond0'] = {'enabled': True}
        
        # 移动键值
        for k in flat_keys:
            if k in net_config:
                net_config['bond0'][k] = net_config.pop(k)

    # 3. 合并以太网接口
    if 'ethernets' not in net_config:
        net_config['ethernets'] = {}
    
    for iface in profile.get('ethernets', []):
        if iface not in net_config['ethernets']:
            if unified_naming:
                # [模式 A] 统一命名
                # iface 已经是短名称 (e.g. ens111f0)
                # 注入 match 规则以匹配 ens111f0 或 ens111f0np0
                net_config['ethernets'][iface] = {
                    'match': {'name': f"{iface}*"},
                    'set-name': iface
                }
            else:
                # [模式 B] 原始命名
                # iface 是 Profile 中的原始名称 (e.g. ens111f0np0)
                # 不进行重命名，假设硬件名称与 Profile 完全一致
                net_config['ethernets'][iface] = {}

    # 4. 合并 Bond 配置
    for bond_name, bond_profile in profile.get('bonds', {}).items():
        # 如果节点配置中不存在 bond，则确保创建它 (以承载接口/参数)
        # 如果用户未定义，我们假设 enabled=True，因为 Profile 规定了它。
        if bond_name not in net_config:
            # 特殊情况: IDC2 中的 bond1 可能是可选的或未配置的？
            # 用户表示 "IDC2 是 bond0+bond1"，意味着它应该存在。
            # 我们启用它。如果没有提供 IP，它将只是一个没有 IP 的 Bond (二层)。
            # 更新: 如果是 IDC2 (或任何双 Bond Profile)，我们希望尽可能尊重用户的显式配置。
            # 但如果完全缺失，我们默认为启用，以便挂载接口。
            net_config[bond_name] = {'enabled': True}
            
        bond_config = net_config[bond_name]
        
        # 如果未指定，确保 enabled 默认为 True (因为 Profile 中包含它)
        if 'enabled' not in bond_config:
            bond_config['enabled'] = True
        
        # 合并接口 (以 Profile 为准)
        bond_config['interfaces'] = bond_profile['interfaces']
        
        # 合并参数 (Profile 为默认值)
        if 'parameters' not in bond_config:
            bond_config['parameters'] = bond_profile.get('parameters', {})

        # 合并路由 (Profile 为默认注入)
        if 'routes' in bond_profile:
             user_routes = bond_config.get('routes', [])
             # 合并用户路由和 Profile 路由
             bond_config['routes'] = user_routes + bond_profile['routes']

        # 5. 自动注入 DNS (全局默认)
        # 仅在配置了 IP (意味着三层使用) 且缺少 nameservers 时注入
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
    # 应用网络 Profile 以填充接口和 Bond
    apply_network_profile(node)

    with open(os.path.join(TEMPLATE_DIR, 'user-data.template'), 'r', encoding='utf-8') as f:
        template_content = f.read()
        
    template = Template(template_content)
    
    # 准备上下文
    ctx = node.copy()
    ctx['HOSTNAME'] = node['hostname']
    # 处理 root 密码 (chpasswd 使用明文) 并可选择哈希
    raw_password = node['os']['root_password']
    ctx['ROOT_PASSWORD_TEXT'] = raw_password
    
    # chpasswd 渲染选项
    ctx['CHPASSWD_STYLE'] = node['os'].get('chpasswd_style', 'list') # 默认为标准的 'list' 格式
    ctx['CHPASSWD_EXPIRE'] = str(node['os'].get('chpasswd_expire', False)).lower()
    ctx['CHPASSWD_ENCRYPTED'] = str(node['os'].get('chpasswd_encrypted', False)).lower()

    ctx['ROOT_FSTYPE'] = node['os']['filesystem']
    
    # 将 os.type 映射到 autoinstall source.id
    # 有效值: 'minimal' -> 'ubuntu-server-minimal', 'server' -> 'ubuntu-server'
    os_type = node['os'].get('type', 'server').lower()
    
    if os_type == 'minimal':
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server-minimal'
    elif os_type == 'server':
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server'
    else:
        # 回退还是报错？为了安全起见，默认为 server 但记录警告
        print(f"Warning: Unknown os.type '{os_type}' for {node['hostname']}. Defaulting to 'ubuntu-server'.")
        ctx['INSTALL_SOURCE_ID'] = 'ubuntu-server'

    ctx['NVIDIA_VERSION'] = node['gpu']['nvidia_version']
    ctx['CUDA_VERSION'] = node['gpu']['cuda_version']
    
    # NVLink 逻辑: 显式配置 > 推断 > 默认
    # 最佳实践: 约定优于配置
    if 'nvlink' in node.get('gpu', {}):
        # 允许在 nodes.yaml 中显式覆盖
        nvlink_val = node['gpu']['nvlink']
        source = "explicit config"
    else:
        # 基于主机名推断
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
    
    # 调试 NVLINK 值
    print(f"DEBUG: Node {node['hostname']} NVLINK value: {ctx['NVLINK']} (Source: {source})")

    # 生成存储配置
    # layout_type = node.get('storage_layout', 'phase2-4090')
    layout_type = infer_storage_layout(node['hostname'])
    print(f"DEBUG: Node {node['hostname']} storage layout: {layout_type}")
    ctx['STORAGE_LAYOUT'] = layout_type
    
    # 安装阶段最小化网络: 选择 installer_iface 或回退
    installer_iface = node['network'].get('installer_iface')
    if not installer_iface:
        # 回退: 如果可用则使用第一个 bond0 接口，否则使用第一个声明的以太网接口，否则使用 'eth0'
        if 'bond0' in node['network'] and node['network']['bond0'].get('interfaces'):
            installer_iface = node['network']['bond0']['interfaces'][0]
        else:
            eths = node['network'].get('ethernets', {})
            installer_iface = next(iter(eths.keys()), 'eth0')
    raw_min_yaml = generate_min_network_yaml(installer_iface)
    lines = raw_min_yaml.splitlines()
    indented_lines = ['  ' + line for line in lines]
    ctx['INSTALLER_NETWORK_CONFIG'] = '\n'.join(indented_lines)
    
    # 写入目标的完整 netplan 配置 (00-installer-config.yaml)
    final_yaml = generate_network_yaml(node['network'])
    ctx['FINAL_NETPLAN_YAML'] = final_yaml
    ctx['FINAL_NETPLAN_YAML_BASE64'] = base64.b64encode(final_yaml.encode('utf-8')).decode('utf-8')
    ctx['SERVER_IP'] = SERVER_IP
    
    # 计算资源 URL 前缀 (用于下载脚本等)
    web_root = '/usr/share/nginx/html'
    try:
        rel_path = os.path.relpath(OUTPUT_RES_DIR, web_root)
        if rel_path.startswith('..'):
             res_url_path = "res"
        else:
             res_url_path = rel_path.replace(os.sep, '/')
    except:
        res_url_path = "res"
    
    # 处理当前目录 '.'
    if res_url_path == '.': 
        res_url_path = ''
    
    # 移除开头的斜杠 (如果有)
    if res_url_path.startswith('/'):
        res_url_path = res_url_path[1:]
        
    ctx['RES_URL'] = f"http://{SERVER_IP}/{res_url_path}".rstrip('/')
    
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
        
        # 确定 user-data 路径
        # 计算相对于 Web 根目录的路径以支持自定义 OUTPUT_RES_DIR
        # 默认 Web 根目录: /usr/share/nginx/html
        # 动态计算 User-Data 的 URL 路径
        # 逻辑：根据用户指定的 --output-res-dir 参数，计算其相对于 Nginx 根目录的相对路径
        # 目的：支持多期项目（如 /res/cxn 和 /res）共存，确保 Autoinstall 能准确找到配置文件
        web_root = '/usr/share/nginx/html'
        
        # 规范化路径以进行比较 (处理可能的尾部斜杠)
        # 我们使用字符串替换来处理可能的跨平台执行问题
        # 如果脚本在 Windows 上运行但使用 Linux 路径 (虽然此用例不太可能)
        # 但最好依赖 os.path 逻辑，假设脚本在目标机器上运行。
        
        try:
            # 我们使用 os.path.relpath 查找相对于 Web 根目录的路径
            # 这假设 OUTPUT_RES_DIR 是 web_root 的子目录
            rel_path = os.path.relpath(OUTPUT_RES_DIR, web_root)
            
            # 如果 rel_path 以 '..' 开头，则表示它不在 web_root 内
            if rel_path.startswith('..'):
                # 如果在 Web 根目录之外，则回退到默认值
                url_prefix = "res/nodes" 
                print(f"Warning: OUTPUT_RES_DIR ({OUTPUT_RES_DIR}) is not under {web_root}. defaulting to /res/nodes/")
            else:
                url_prefix = rel_path.replace(os.sep, '/')
        except ValueError:
            # 处理路径位于不同驱动器的情况 (Windows)
            url_prefix = "res/nodes"

        mac_folder = mac.replace(':', '-')
        
        # 构建动态 URL
        # 确保 url_prefix 没有用于连接的前导斜杠，但我们正在构建 URL 字符串
        # 格式: http://IP/rel_path/nodes/mac_folder/
        
        # 清理 url_prefix 以确保其对 URL 有效
        if url_prefix == '.':
            url_prefix = ''
            
        full_url_path = f"{url_prefix}/nodes/{mac_folder}/"
        # 以防万一，删除双斜杠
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

def generate_common_scripts(output_base_dir):
    """
    生成通用辅助脚本，如 UEFI 启动顺序修复脚本。
    """
    scripts_dir = os.path.join(output_base_dir, 'scripts')
    ensure_dir(scripts_dir)
    
    # 1. fix_boot_order.sh
    fix_boot_content = r"""#!/bin/bash
# Fix UEFI Boot Order to prioritize 'ubuntu' entry
# Generated by UDS

echo "Fixing UEFI Boot Order..."

# Ensure efibootmgr is available
if ! command -v efibootmgr &> /dev/null; then
    echo "efibootmgr not found. Attempting to install..."
    apt-get update && apt-get install -y efibootmgr
fi

# Find the Boot ID for 'ubuntu'
# Output format example: Boot0001* ubuntu
BOOT_ENTRY=$(efibootmgr | grep -i "ubuntu" | head -n 1)

if [ -z "$BOOT_ENTRY" ]; then
    echo "No 'ubuntu' boot entry found."
    exit 0
fi

# Extract ID (e.g., 0001)
BOOT_ID=$(echo "$BOOT_ENTRY" | grep -oE '^Boot[0-9]{4}' | sed 's/Boot//')

echo "Found ubuntu boot entry ID: $BOOT_ID"

# Get current BootOrder
# Output format: BootOrder: 0001,0002,0000
CURRENT_ORDER=$(efibootmgr | grep "^BootOrder:" | awk '{print $2}')

if [ -z "$CURRENT_ORDER" ]; then
    echo "No BootOrder found. Setting $BOOT_ID as first."
    efibootmgr -o "$BOOT_ID"
else
    # Check if it's already first
    FIRST_ID=$(echo "$CURRENT_ORDER" | cut -d',' -f1)
    if [ "$FIRST_ID" == "$BOOT_ID" ]; then
        echo "ubuntu ($BOOT_ID) is already the first boot option."
    else
        echo "Setting $BOOT_ID as the first boot option..."
        
        # Remove BOOT_ID from existing order to avoid duplicates
        CLEAN_ORDER=$(echo "$CURRENT_ORDER" | sed "s/$BOOT_ID,//g" | sed "s/,$BOOT_ID//g")
        
        # Prepend new ID
        if [ -z "$CLEAN_ORDER" ]; then
             NEW_ORDER="$BOOT_ID"
        else
             NEW_ORDER="$BOOT_ID,$CLEAN_ORDER"
        fi
        
        efibootmgr -o "$NEW_ORDER"
        
        if [ $? -eq 0 ]; then
            echo "Boot order updated successfully."
        else
            echo "Failed to update boot order."
        fi
    fi
fi
"""
    script_path = os.path.join(scripts_dir, 'fix_boot_order.sh')
    with open(script_path, 'w', encoding='utf-8') as f:
        f.write(fix_boot_content)
    print(f"Generated script: {script_path}")

def main():
    parser = argparse.ArgumentParser(description='PXE 配置生成器')
    parser.add_argument('--mac', help='按 MAC 地址过滤')
    parser.add_argument('--output-res-dir', help='覆盖输出资源目录')
    parser.add_argument('--output-tftp-dir', help='覆盖输出 TFTP 目录')
    parser.add_argument('--server-ip', help='覆盖 URL 中的服务器 IP')
    args = parser.parse_args()
    
    global OUTPUT_RES_DIR, OUTPUT_TFTP_DIR, SERVER_IP
    if args.output_res_dir:
        OUTPUT_RES_DIR = args.output_res_dir
    if args.output_tftp_dir:
        OUTPUT_TFTP_DIR = args.output_tftp_dir
    if args.server_ip:
        SERVER_IP = args.server_ip
    
    # 生成通用脚本
    generate_common_scripts(OUTPUT_RES_DIR)
    
    nodes_path = os.path.join(PROJECT_ROOT, 'conf', 'nodes.yaml')
    if not os.path.exists(nodes_path):
        nodes_path = os.path.join(PROJECT_ROOT, 'nodes.yaml')

    with open(nodes_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
        
    nodes = data.get('nodes', [])
    global_config = data.get('global_config', {})

    # 将全局配置注入到每个节点 (继承逻辑)
    for node in nodes:
        if 'network_unified_naming' not in node and 'network_unified_naming' in global_config:
            node['network_unified_naming'] = global_config['network_unified_naming']
    
    if args.mac:
        target_node = next((n for n in nodes if n['mac'] == args.mac), None)
        if not target_node:
            print(f"Node with MAC {args.mac} not found in nodes.yaml")
            sys.exit(1)
        # 如果按 MAC 过滤，我们需要为其生成 user-data
        # 并可能更新 grub.cfg 以默认指向它？
        # 目前，为了安全起见，是重新生成所有内容，还是仅生成该节点？
        # 用户提到 "临时刷一台"。
        # 策略：仅为目标节点生成 user-data，并生成仅包含该目标的 grub.cfg。
        nodes = [target_node]
        
    for node in nodes:
        # 生成 user-data
        mac = node['mac']
        # 格式化 MAC 地址以用作路径 (兼容 Windows 和 URL)
        mac_folder = mac.replace(':', '-')
        
        # 路径结构: .../res/nodes/<mac_folder>/user-data
        output_path = os.path.join(OUTPUT_RES_DIR, 'nodes', mac_folder, 'user-data')
        generate_user_data(node, output_path)
        
        # 同时生成空的 meta-data
        with open(os.path.join(os.path.dirname(output_path), 'meta-data'), 'w', encoding='utf-8') as f:
            f.write(f"instance-id: {mac}\nlocal-hostname: {node['hostname']}")

        # [优化] 生成空的 vendor-data 以消除 Autoinstall 过程中的 404 等待
        # Cloud-init 会尝试获取 vendor-data，如果 404 会多次重试导致卡顿
        with open(os.path.join(os.path.dirname(output_path), 'vendor-data'), 'w', encoding='utf-8') as f:
            f.write("#cloud-config\n{}")

    # 生成 grub.cfg
    grub_path = os.path.join(OUTPUT_TFTP_DIR, 'grub.cfg')
    generate_grub_cfg(nodes, grub_path)

if __name__ == "__main__":
    main()
