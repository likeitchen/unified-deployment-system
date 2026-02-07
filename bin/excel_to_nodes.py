import sys
import os
import argparse
import yaml

# 尝试导入 pandas
try:
    import pandas as pd
except ImportError:
    print("Error: 'pandas' module not found.")
    print("Please install required dependencies:")
    print("  pip install pandas openpyxl pyyaml")
    sys.exit(1)

def generate_template(output_path):
    """生成 Excel 模板文件"""
    df = pd.DataFrame(columns=[
        'mac', 'hostname', 'ip', 'netmask', 'gateway', 
        'os_version', 'os_type', 'filesystem', 'root_password', 'chpasswd_style',
        'bond1_enabled', 'bond1_ip', 'bond1_netmask', 'bond1_routes',
        'variant', 'nvidia_version', 'cuda_version', 'nvlink',
        'remark'
    ])
    # 添加示例数据
    df.loc[0] = [
        'aa:bb:cc:dd:ee:ff', 'XJ-DC2-R4090-001', '10.2.22.100', '255.255.255.192', '10.2.22.254',
        'ubuntu22044', 'server', 'xfs', 'password123', 'users',
        'true', '10.2.21.100', '255.255.255.192', '10.2.21.128/26 via 10.2.21.62, 10.2.21.64/26 via 10.2.21.62',
        '', '575', '12.9', 'false',
        'variant说明: 留空=默认(g13/ens13f0,ens49f0); g12=旧款网卡(ens111f0,ens121f0); 仅影响网络配置推断'
    ]
    df.to_excel(output_path, index=False)
    print(f"Template generated: {output_path}")

def convert_excel_to_yaml(excel_path, output_yaml):
    """将 Excel 转换为 nodes.yaml"""
    try:
        df = pd.read_excel(excel_path)
    except Exception as e:
        print(f"Error reading Excel file: {e}")
        sys.exit(1)
    
    # 清理列名 (去除空格)
    df.columns = df.columns.str.strip()
    
    nodes = []
    
    for index, row in df.iterrows():
        # 跳过 MAC 为空的行
        if pd.isna(row.get('mac')):
            continue
            
        node = {
            'mac': str(row['mac']).strip(),
            'hostname': str(row['hostname']).strip(),
            'os': {
                'version': str(row.get('os_version', 'ubuntu22044')).strip(),
                'type': str(row.get('os_type', 'server')).strip(),
                'filesystem': str(row.get('filesystem', 'xfs')).strip(),
                'root_password': str(row.get('root_password', '123456')).strip()
            },
            'network': {},
            'gpu': {
                'nvidia_version': str(row.get('nvidia_version', '575')).strip(),
                'cuda_version': str(row.get('cuda_version', '12.9')).strip()
            }
        }
        
        # 处理 chpasswd_style
        if not pd.isna(row.get('chpasswd_style')) and str(row['chpasswd_style']).strip():
            node['os']['chpasswd_style'] = str(row['chpasswd_style']).strip()

        # 处理 NVLink (可选)
        if not pd.isna(row.get('nvlink')) and str(row['nvlink']).strip():
            val = str(row['nvlink']).strip().lower()
            if val in ('true', 'yes', '1'):
                node['gpu']['nvlink'] = True
            elif val in ('false', 'no', '0'):
                node['gpu']['nvlink'] = False
        
        # 处理 Variant (如 g12)
        if not pd.isna(row.get('variant')) and str(row['variant']).strip():
             node['variant'] = str(row['variant']).strip()

        # 处理 Bond0 (业务网)
        if not pd.isna(row.get('ip')):
            node['network']['bond0'] = {
                'ip': str(row['ip']).strip(),
                'netmask': str(row.get('netmask', '255.255.255.0')).strip(),
                'gateway': str(row.get('gateway', '')).strip()
            }
            
        # 处理 Bond1 (存储网/管理网)
        has_bond1_ip = not pd.isna(row.get('bond1_ip'))
        bond1_enabled_raw = str(row.get('bond1_enabled', '')).strip().lower()
        
        is_bond1_enabled = True # Default
        if bond1_enabled_raw in ('false', 'no', '0'):
            is_bond1_enabled = False
        
        # 只要有 IP 或者 explicit enabled，就处理
        if has_bond1_ip or bond1_enabled_raw in ('true', 'yes', '1'):
            bond1 = {
                'enabled': is_bond1_enabled,
                'ip': str(row['bond1_ip']).strip() if has_bond1_ip else "",
                'netmask': str(row.get('bond1_netmask', '255.255.255.0')).strip()
            }
            
            # 处理静态路由 (支持逗号分隔多个路由)
            # 格式: 10.2.21.128/26 via 10.2.21.62
            if not pd.isna(row.get('bond1_routes')):
                routes = []
                raw_routes = str(row['bond1_routes']).split(',')
                for r in raw_routes:
                    if ' via ' in r:
                        parts = r.strip().split(' via ')
                        if len(parts) == 2:
                            routes.append({
                                'to': parts[0].strip(),
                                'via': parts[1].strip()
                            })
                if routes:
                    bond1['routes'] = routes
            
            node['network']['bond1'] = bond1
            
        nodes.append(node)
        
    final_data = {'nodes': nodes}
    
    # 使用 safe_dump 生成 YAML
    with open(output_yaml, 'w', encoding='utf-8') as f:
        yaml.dump(final_data, f, sort_keys=False, allow_unicode=True)
        
    print(f"Successfully converted {len(nodes)} nodes to {output_yaml}")

def main():
    parser = argparse.ArgumentParser(description="Convert Excel inventory to nodes.yaml")
    parser.add_argument('--template', action='store_true', help="Generate a template Excel file")
    parser.add_argument('--input', '-i', help="Input Excel file path")
    parser.add_argument('--output', '-o', default='nodes.yaml', help="Output YAML file path")
    
    args = parser.parse_args()
    
    if args.template:
        generate_template(args.output if args.output != 'nodes.yaml' else 'inventory_template.xlsx')
        return
        
    if not args.input:
        parser.print_help()
        sys.exit(1)
        
    convert_excel_to_yaml(args.input, args.output)

if __name__ == "__main__":
    main()
