

# Unified Deployment System (UDS)

## 项目简介

UDS 是一个专为大规模异构数据中心设计的自动化部署系统。它基于 PXE 和 Ubuntu Autoinstall 技术，通过**智能配置推断**和**动态模板生成**，实现了从裸金属到 GPU 集群的一键式交付。

**核心设计哲学**：Convention over Configuration（约定优于配置）

## 核心特性

### 智能配置推断

UDS 的核心优势在于**通过 Hostname 识别硬件与网络架构**。系统会根据主机名的命名规则，自动推断出该节点所属的数据中心、机型规格以及对应的网络/存储模板。

#### IDC 位置推断

| 推断依据 | 推断结果 | 影响范围 |
|---------|---------|---------|
| 包含 `DC1` | 一期 (IDC1) | 网络拓扑（单 Bond）、存储策略 |
| 包含 `DC2` | 二期 (IDC2) | 网络拓扑（双 Bond）、路由策略 |

#### 机型规格推断

| 推断依据 | 推断结果 | 影响范围 |
|---------|---------|---------|
| 包含 `A100` | 高性能训练节点 | NVLink=True, Profile=idc1-a100 |
| 包含 `R4090` | 推理节点 | NVLink=False, Profile=idc1/2-4090 |

#### 网络变体

| 推断依据 | 推断结果 | 影响范围 |
|---------|---------|---------|
| 显式指定 `variant: g12` | G12 定制版 | 网卡接口名称 (ens111f0/121f0) |
| 默认（留空） | G13 标准版 | 网卡接口名称 (ens13f0/49f0) |

### 存储布局映射

| 布局模式 | 磁盘结构 | 适用场景 |
|---------|---------|---------|
| phase1-a100 | `/dev/sda` (系统) + 4x NVMe (数据) | 一期 A100 训练集群 |
| phase1-4090 | `/dev/sda` (系统) + `/dev/sdb` (数据) | 一期 4090 推理集群 |
| phase2-4090 | `/dev/sda` (系统) + 2x NVMe (数据) | 二期 4090 标准节点 |

### 网络接口映射

| Profile 名称 | 物理接口 | 组网模式 | 适用场景 |
|-------------|---------|---------|---------|
| idc1-a100 | ens81f0, ens81f1 | 单平面 (Bond0) | DC1 A100 |
| idc1-4090-g13 | ens13f0, ens49f0 | 单平面 (Bond0) | DC1 4090（默认） |
| idc1-4090-g12 | ens111f0, ens121f0 | 单平面 (Bond0) | DC1 4090（旧款） |
| idc2-4090 | Bond0: ens17f0, ens20f0<br>Bond1: ens17f1, ens20f1 | 双平面 | DC2 4090 |

### 自动化 Inventory 管理

提供 Excel 导入工具，支持从采购清单直接生成配置。

**主要功能**：
- **自动转换**：将 Excel 表格转换为系统可识别的 `nodes.yaml`
- **模板生成**：支持一键生成标准化 Excel 模板
- **智能默认值**：自动填充 OS 版本、GPU 驱动版本等

**Excel 模板字段**：

| 字段名 | 说明 | 示例 |
|-------|------|------|
| hostname | 核心字段，用于触发智能推断逻辑 | XJ-DC1-A100-001 |
| variant | 网络变体（G12/G13），留空使用默认值 | g12 或（空） |
| bond1_enabled | 是否启用 Bond1（DC2 专用） | true / false |
| bond1_routes | Bond1 静态路由，支持多条（逗号分隔） | 10.2.21.128/26 via 10.2.21.62 |
| nvidia_version | 指定 NVIDIA 驱动版本 | 575 |
| nvlink | 强制开启/关闭 NVLink（覆盖推断结果） | true / false |

### 动态模板引擎

- 使用 Jinja2 模板技术，生成 100% 兼容 Cloud-init 的 YAML 配置
- 支持一键切换系统盘格式（xfs/ext4）
- 自动生成复杂的 Bond/VLAN/Route 配置（Netplan）
- 自动注入 NVIDIA 驱动、CUDA 和 Fabric Manager

### 企业级最佳实践

**全平台网卡名称兼容**：
在异构数据中心中，不同 OS 内核版本会导致网卡接口名称不一致（如 `ens17f0` vs `ens17f0np0`）。UDS 通过 Match & Rename 机制彻底屏蔽了这一差异，系统自动将物理接口标准化为不带后缀的形式。

**自动化 Boot Order 修复**：
针对 Ubuntu 20.04.6 等特定版本在 Autoinstall 完成后会错误修改 BIOS Boot Order 的问题，UDS 内置了自动修复机制。

## 系统架构

```
+------------------+     +-------------------+     +------------------+
| conf/nodes.yaml  | --> |   bin/uds.py      | --> | res/nodes/MAC/   |
+------------------+     +-------------------+     |   user-data      |
       |                         |                 +------------------+
       |                         |                 +------------------+
+------------------+     +-------------------+     | tftp/grub.cfg    |
| Excel Inventory  | --> | excel_to_nodes.py| --> +------------------+
+------------------+     +-------------------+             |
                                                      | PXE Boot
+------------------+     +-------------------+             v
| templates/       | --> |   bin/uds.py      | <-- Bare Metal Node
+------------------+     +-------------------+
```

## 目录结构

### 源码结构

- `bin/`：核心程序
  - `uds.py`：主生成逻辑
  - `excel_to_nodes.py`：Excel 导入工具
- `conf/`：配置文件（nodes.yaml）
- `templates/`：Autoinstall 模板
- `res/`：静态资源构建目录

### 后端部署结构

**HTTP 服务目录**（存放系统安装所需的静态资源）：

```
/usr/share/nginx/html
├── res/
│   ├── nodes/              # 生成的节点配置目录
│   │   └── <MAC>/
│   │       ├── user-data   # Cloud-init 自动化安装配置
│   │       ├── meta-data   # 实例元数据
│   │       └── vendor-data # 厂商数据
│   ├── build-essential/    # 离线编译环境包
│   ├── nvidia/             # NVIDIA GPU 驱动安装包
│   └── cuda/               # CUDA Toolkit 安装包
└── ubuntu-*.iso            # 挂载的 OS 镜像文件
```

**TFTP 服务目录**（存放 PXE 引导程序和内核文件）：

```
/var/lib/tftpboot
├── UEFI 引导文件
│   ├── grubx64.efi         # UEFI 引导加载程序
│   ├── bootx64.efi         # UEFI 默认引导程序
│   └── grub.cfg            # UEFI 全局引导菜单
├── Legacy BIOS 引导文件
│   ├── pxelinux.0          # BIOS 引导加载程序
│   ├── pxelinux.cfg/
│   └── ldlinux.c32
└── 内核资源目录
    ├── ubuntu22044/
    │   ├── vmlinuz
    │   └── initrd
    └── ubuntu24043/
```

## 竞品对比

| 维度 | UDS | MAAS | Ironic | Digital Rebar |
|-----|-----|------|--------|---------------|
| **定位** | 轻量级配置引擎 | 全生命周期管理平台 | 云平台裸金属组件 | 基础设施流水线平台 |
| **架构复杂度** | 极低（无数据库/无守护进程） | 高 | 极高 | 中 |
| **配置方式** | Config as Code (YAML/Excel) | Web UI / API | API / CLI | CLI / IaC |
| **网络管理** | 依赖外部 DHCP | 内置 DHCP/DNS/IPAM | 依赖 Neutron | 内置 DHCP |
| **适用场景** | 中小规模（100-2000台） | 大规模、从零构建网络环境 | 私有云平台建设 | 复杂异构硬件流水线 |
| **优势** | 部署快、修改逻辑简单、无状态 | 官方支持好、功能全 | 租户隔离能力强 | 流程编排能力强 |

**适用场景**：UDS 适合那些**已有网络基础设施**，只需要一个**快速、稳定、可定制**的工具来批量部署操作系统和驱动的团队。

## 快速开始

请参阅 [QUICKSTART.md](./QUICKSTART.md) 获取详细的操作指南。

## 配置示例

### nodes.yaml 极简示例

```yaml
nodes:
  - mac: "aa:bb:cc:dd:ee:ff"
    hostname: "XJ-DC2-R4090-001"  # 自动推断网络模型和存储布局
    os:
      version: "ubuntu22044"
      filesystem: "xfs"
    network:
      bond0:
        ip: "10.2.22.100"
        netmask: "255.255.255.192"
        gateway: "10.2.22.254"
      bond1:
        enabled: true
        ip: "10.2.21.100"
        netmask: "255.255.255.192"
        routes:
          - to: "10.2.21.128/26"
            via: "10.2.21.62"
```