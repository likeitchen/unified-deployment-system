# PXE 自动化安装生成器使用说明

## 概览
- 通过 nodes.yaml 统一描述每台机器（MAC 绑定）、操作系统版本、安装类型、文件系统、GPU、网络（双 Bond 与路由）。
- 使用 pxe_gen.py 渲染：
  - /var/lib/tftpboot/grub.cfg（PXE 引导菜单）
  - /usr/share/nginx/html/res/nodes/<MAC>/{user-data,meta-data}（autoinstall 配置）
- 模板位于 templates/，其中 user-data.template 使用 {{NETWORK_CONFIG}} 注入 Netplan。

## 文件与路径
- 生成脚本与配置：/opt/pxe-gen 或工程根目录
  - pxe_gen.py
  - nodes.yaml
  - templates/
  - requirements.txt
- Web 根目录：/usr/share/nginx/html
  - /usr/share/nginx/html/res/nodes/<MAC>/{user-data,meta-data}
  - /usr/share/nginx/html/ubuntu-22.04.4-live-server-amd64.iso
- TFTP 根目录：/var/lib/tftpboot
  - /var/lib/tftpboot/ubuntu22044/{vmlinuz,initrd}
  - /var/lib/tftpboot/grub.cfg

## 准备工作
- 安装服务：apt install nginx isc-dhcp-server tftpd-hpa python3 python3-pip
- 启动服务：systemctl enable --now nginx tftpd-hpa isc-dhcp-server
- 准备镜像：
  - mount -o loop ubuntu-22.04.4-live-server-amd64.iso /mnt
  - mkdir -p /var/lib/tftpboot/ubuntu22044
  - cp /mnt/casper/vmlinuz /var/lib/tftpboot/ubuntu22044/vmlinuz
  - cp /mnt/casper/initrd /var/lib/tftpboot/ubuntu22044/initrd
  - cp ubuntu-22.04.4-live-server-amd64.iso /usr/share/nginx/html/
- DHCP（UEFI）：
  - next-server <TFTP_IP>
  - filename "grubnetx64.efi"

## nodes.yaml 关键字段
- nodes[].mac：唯一标识，决定 user-data/meta-data 输出目录
- nodes[].os：
  - version：如 ubuntu22044（与 TFTP 版本目录关联）
  - type：server 或 minimal（映射到 source.id）
  - filesystem：xfs 或 ext4
  - root_password：明文，仅用于 chpasswd 设置 root
- nodes[].network：
  - ethernets：用于声明 bond 成员接口为空映射（如 {}）
  - bond0 / bond1：
    - enabled：true/false
    - interfaces：[成员接口列表]
    - ip + netmask：生成 addresses（CIDR）
    - gateway：生成默认路由（to: default）
    - nameservers.addresses：[DNS 列表]
    - routes：自定义静态路由列表
- nodes[].gpu：nvidia_version、cuda_version、nvlink

## 生成命令
- 安装依赖：pip3 install -r requirements.txt
- 全量生成：python3 pxe_gen.py
- 单节点生成：python3 pxe_gen.py --mac <MAC>
- 覆盖路径/IP（用于非默认目录或测试）：
  - python3 pxe_gen.py --output-res-dir /usr/share/nginx/html/res --output-tftp-dir /var/lib/tftpboot --server-ip 10.2.24.5

## 验证
- 访问 http://<SERVER_IP>/res/nodes/<MAC>/user-data 与 meta-data
- 检查 /var/lib/tftpboot/ubuntu22044/{vmlinuz,initrd}
- 检查 /var/lib/tftpboot/grub.cfg：
  - url=http://<SERVER_IP>/ubuntu-22.04.4-live-server-amd64.iso
  - ds=nocloud-net\;s=http://<SERVER_IP>/res/nodes/<MAC>/
  - 不应包含反引号（`）

## 注意事项
- 普通用户（user）密码固定为模板中的生产哈希；root 密码仅通过 chpasswd 明文设置。
- 接口命名需与安装后系统一致；若硬件平台命名不同，更新 nodes.yaml 的 interfaces 后重生成。

