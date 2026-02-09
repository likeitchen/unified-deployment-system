# Unified Deployment System (UDS)

UDS 是一个专为大规模异构数据中心设计的自动化部署系统。它基于 PXE 和 Ubuntu Autoinstall 技术，通过**智能配置推断**和**动态模板生成**，实现了从裸金属到 GPU 集群的一键式交付。

核心设计哲学：**Convention over Configuration（约定优于配置）**。

---

## 核心特性 (Key Features)

### 1. 智能配置推断 (Intelligent Inference)

UDS 的核心优势在于**通过 Hostname 识别硬件与网络架构**。系统会根据主机名的命名规则，自动推断出该节点所属的数据中心（IDC）、机型规格（Model）以及对应的网络/存储模板。

#### A. 多维推断逻辑表

| 维度 | 推断依据 (Hostname Pattern) | 推断结果 | 影响范围 |
| :--- | :--- | :--- | :--- |
| **IDC 位置** | 包含 `DC1` | **一期 (IDC1)** | 网络拓扑 (单 Bond)、存储策略 |
| | 包含 `DC2` | **二期 (IDC2)** | 网络拓扑 (双 Bond)、路由策略 |
| **机型规格** | 包含 `A100` | **高性能训练节点** | NVLink=True, Profile=idc1-a100 |
| | 包含 `R4090` | **推理节点** | NVLink=False, Profile=idc1/2-4090 |
| **网络变体** | 显式指定 `variant: g12` | **G12 定制版** | 网卡接口名称 (ens111f0/121f0) |
| | 默认 (留空) | **G13 标准版** | 网卡接口名称 (ens13f0/49f0) |

#### B. 存储布局映射 (Storage Layout)

| 布局模式 | 磁盘结构 | 适用场景 |
| :--- | :--- | :--- |
| **phase1-a100** | `/dev/sda` (Sys) + 4x NVMe (Data) | 一期 A100 训练集群 |
| **phase1-4090** | `/dev/sda` (Sys) + `/dev/sdb` (Data) | 一期 4090 推理集群 |
| **phase2-4090** | `/dev/sda` (Sys) + 2x NVMe (Data) | 二期 4090 标准节点 |

#### C. 网络接口映射 (Network Profiles)

**核心设计：配置与代码分离 (Configuration as Code)**

UDS 遵循**开源与通用性**的设计原则，将网络拓扑定义从代码中完全剥离。所有硬件机型的网络配置文件均存放在 `conf/profiles.yaml` 中。

**为什么需要屏蔽底层差异？**

在企业级数据中心中，硬件和操作系统版本的迭代会导致底层设备名称出现“混乱”。根据实际业务场景，我们面临以下三种情况：

1.  **Ubuntu 20.04.6**：所有设备网卡均**不带** `npX` 后缀（如 `ens17f0`）。
2.  **Ubuntu 24.04.x (一期设备)**：所有设备网卡均**带** `npX` 后缀（如 `ens17f0np0`）。
3.  **Ubuntu 24.04.x (二期 4090)**：部分新硬件又变回了**不带** `npX` 后缀。

如果按照传统方式，运维人员需要维护三套不同的网络配置文件，极易出错。

**UDS 的解决方案：**

1.  **Profiles 抽象 (`conf/profiles.yaml`)**：在 YAML 中定义准确的硬件网络拓扑。支持为不同机型（如 `idc1-a100` 或 `idc2-4090`）定义不同的物理接口名称。
2.  **统一命名策略 (`network_unified_naming`)**：
    - **False (默认/推荐)**：严格遵循 Profile 定义。这是最稳健、最“开源友好”的方式。Profile 写什么，配置就生成什么。
    - **True (兼容模式)**：启用自动规范化。无论底层识别出什么名字（`ens17f0`, `ens17f0np0`），UDS 都会通过 **Match & Rename** 机制将其统一为短名称。适用于同一硬件在不同内核版本下名称不一致的场景。

**可控性**：默认策略为 `false`（显式优于隐式）。如需开启兼容模式，可在 `nodes.yaml` 中设置 `network_unified_naming: true`。

| Profile 名称 | 统一逻辑接口 (Standard) | 底层物理接口 (Raw Examples) | 适用场景 |
| :--- | :--- | :--- | :--- |
| **idc1-a100** | `ens81f0np0`, `ens81f1np0` | `ens81f0np0`, `ens81f1np0` | DC1 A100 (保留 npX) |
| **idc1-4090-g13** | `ens13f0np0`, `ens49f0np0` | `ens13f0np0`, `ens49f0np0` | DC1 4090 (默认) |
| **idc2-4090** | Bond0: `ens17f0`, `ens20f0`<br>Bond1: `ens17f1`, `ens20f1` | `ens17f0`/`ens20f0` | DC2 4090 (短名称) |

> **总结**：程序自动处理了复杂性，同时保留了极高的灵活性。您只需修改 `conf/profiles.yaml` 即可适配任意新硬件。

### 2. 自动化 Inventory 管理

为了解决手动编辑 `nodes.yaml` 的繁琐，UDS 提供了 Excel 导入工具，支持从采购清单直接生成配置。

- **脚本位置**: `bin/excel_to_nodes.py`
- **主要功能**:
    - **自动转换**: 将运维人员熟悉的 Excel 表格转换为系统可识别的 `nodes.yaml`。
    - **模板生成**: 支持一键生成包含所有配置项（包括 `bond1_routes`, `nvidia_version` 等）的标准化 Excel 模板。
    - **智能默认值**: 自动填充 OS 版本、GPU 驱动版本等默认值，减少填写工作量。

**Excel 模板字段说明**:
| 字段名 | 说明 | 示例 |
| :--- | :--- | :--- |
| `hostname` | **核心字段**，用于触发智能推断逻辑 | `XJ-DC1-A100-001` |
| `os_version` | 操作系统版本标识 | `ubuntu22044` |
| `os_type` | 安装类型 (server/minimal) | `server` |
| `filesystem` | 根分区文件系统 | `xfs` |
| `root_password` | Root 密码 (明文) | `password123` |
| `chpasswd_style` | chpasswd 格式 (users/list) | `users` |
| `variant` | 网络变体 (G12/G13)，留空则使用默认值 | `g12` 或 (空) |
| `bond1_enabled` | 是否启用 Bond1 (DC2 专用) | `true` / `false` |
| `bond1_routes` | Bond1 静态路由，支持多条 (逗号分隔) | `10.2.21.128/26 via 10.2.21.62` |
| `nvidia_version` | 指定 NVIDIA 驱动版本 | `575` |
| `cuda_version` | CUDA 版本 | `12.9` |
| `nvlink` | 强制开启/关闭 NVLink (覆盖推断结果) | `true` / `false` |
| `network_unified_naming` | 统一网卡命名开关 | `true` / `false` |

### 3. 动态模板引擎
使用 Jinja2 模板技术，结合**严谨的 YAML 生成策略**（无锚点/无别名），确保生成的 `user-data` 100% 兼容 Cloud-init。
- **文件系统灵活切换**：通过 `filesystem` 参数一键切换系统盘格式（xfs/ext4）。
- **网络自动化**：自动生成复杂的 Bond/VLAN/Route 配置（Netplan）。
- **GPU 驱动集成**：安装过程中自动注入 NVIDIA 驱动、CUDA 和 Fabric Manager。

### 4. 企业级最佳实践与疑难攻坚

#### 全平台网卡名称兼容 (Universal Network Interface Compatibility)
在异构数据中心中，不同 OS 内核版本（如 Ubuntu 5.15 vs 6.x）会导致网卡接口名称不一致（例如 `ens17f0` vs `ens17f0np0`）。
UDS 通过底层的 **Match & Rename** 机制彻底屏蔽了这一差异：
- **实现原理**：系统自动为每个物理接口生成 `match: name: <iface>*` 规则，并强制执行 `set-name: <iface>`。
- **效果**：无论底层识别为 `ens17f0np0` 还是 `ens17f0`，系统内部均统一为短名称。
- **价值**：用户仅需维护一份标准的 Profile，无需为不同 OS 版本维护多套网络配置。
- **可选关闭**：当 `network_unified_naming: false` 时，不注入 `match/set-name`，严格使用 Profile 原始名称。

#### 自动化 Boot Order 修复
针对 **Ubuntu 20.04.6** 等特定版本在 Autoinstall 完成后会错误地修改 BIOS Boot Order（导致无限循环 PXE 启动）的问题，UDS 内置了自动修复机制：
- **自动检测**：系统识别特定 OS 版本。
- **自动修复**：在 `late-commands` 阶段注入 `fix_boot_order.sh` 脚本，强制恢复正确的硬盘启动优先级。

---

## 业内竞品对比分析 (Comparison)

为什么选择 UDS 而不是 MAAS 或 Ironic？

| 维度 | UDS (Unified Deployment System) | MAAS (Canonical) | Ironic (OpenStack) | Digital Rebar |
| :--- | :--- | :--- | :--- | :--- |
| **定位** | **轻量级配置引擎** | 全生命周期管理平台 | 云平台裸金属组件 | 基础设施流水线平台 |
| **架构复杂度** | **极低** (无数据库/无守护进程) | 高 (PostgreSQL/Regiond/Rackd) | 极高 (依赖 OpenStack 组件群) | 中 (Golang 单二进制) |
| **配置方式** | **Config as Code (YAML/Excel)** | Web UI / API | API / CLI | CLI / IaC |
| **网络管理** | 依赖外部 DHCP，专注于生成配置 | 内置 DHCP/DNS/IPAM (强管控) | 依赖 Neutron | 内置 DHCP |
| **适用场景** | **中小规模 (100-2000台)**<br>存量网络环境、追求极致交付效率 | 大规模、从零构建网络环境 | 私有云平台建设 | 复杂的异构硬件流水线 |
| **优势** | 部署快、修改逻辑简单 (Python)、无状态 | 官方支持好、功能全 | 租户隔离能力强 | 流程编排能力强 |
| **劣势** | 无状态管理 (需配合监控)、无 Web UI | 系统重、黑盒、排错难 | 部署运维极难 | 商业版昂贵 |

**总结**：UDS 适合那些**已有网络基础设施**（如已有 DHCP/交换机配置），只需要一个**快速、稳定、可定制**的工具来批量把操作系统和驱动装好的团队。

---

## 系统架构 (Architecture)

```mermaid
graph TD
    A["conf/nodes.yaml"] -->|Input| B("bin/uds.py")
    A1["Excel Inventory"] -->|Import| A
    C["templates/user-data.template"] -->|Template| B
    B -->|Inference| B1{"Hostname Inference Engine"}
    B1 -->|Match| B2["Network Profile (DC1/DC2/G12)"]
    B1 -->|Match| B3["Storage Layout (A100/4090)"]
    B2 -->|Hydrate| B4["Full Config"]
    B3 -->|Hydrate| B4
    B4 -->|Generate| D["res/nodes/MAC/user-data"]
    B4 -->|Generate| E["tftp/grub.cfg"]
    F["Bare Metal Node"] -->|PXE Boot| E
    F -->|HTTP Request| D
```

### 目录结构 (Directory Structure)

#### 1. 源码结构 (Source Code)
- `bin/`: 核心程序
    - `uds.py`: 主生成逻辑
    - `excel_to_nodes.py`: Excel 导入工具
- `conf/`: 配置文件目录
    - `nodes.yaml`: 节点信息与业务配置
    - `profiles.yaml`: 硬件网络拓扑定义 (可扩展)
- `templates/`: Autoinstall 模板
- `res/`: 静态资源构建目录

#### 2. 后端部署结构 (Backend Deployment)

**HTTP 服务目录 (`/usr/share/nginx/html`)**
存放系统安装所需的静态资源、配置文件和 OS 镜像。

```text
/usr/share/nginx/html
├── res/
│   ├── nodes/              # [核心] 生成的节点配置目录
│   │   └── <MAC>/          # 按 MAC 地址隔离的节点目录
│   │       ├── user-data   # Cloud-init 自动化安装配置
│   │       ├── meta-data   # 实例元数据
│   │       └── vendor-data # 厂商数据 (空占位，防 404)
│   ├── build-essential/    # [依赖] 离线编译环境包 (GCC, Make 等)
│   │   ├── build-essential-22.04.tar.gz
│   │   └── ...             # 用于在无网环境下编译 NVIDIA 驱动内核模块
│   ├── nvidia/             # [资源] NVIDIA GPU 驱动安装包 (.run 文件)
│   ├── cuda/               # [资源] CUDA Toolkit 安装包
├── ubuntu-*.iso            # [镜像] 挂载的 OS 镜像文件
└── ...
```

**TFTP 服务目录 (`/var/lib/tftpboot`)**
存放 PXE 引导程序和内核文件，同时支持 UEFI 和 BIOS 两种引导模式。

```text
/var/lib/tftpboot
├── UEFI 引导文件 (推荐)
│   ├── grubx64.efi         # UEFI 引导加载程序 (GRUB2)
│   ├── bootx64.efi         # UEFI 默认引导程序
│   └── grub.cfg            # UEFI 全局引导菜单 (指向各节点的 user-data URL)
│
├── Legacy BIOS 引导文件 (兼容)
│   ├── pxelinux.0          # BIOS 引导加载程序 (Syslinux)
│   ├── pxelinux.cfg/       # BIOS 引导配置目录
│   │   └── default         # 默认引导菜单
│   ├── ldlinux.c32         # Syslinux 核心模块
│   └── vesamenu.c32        # 图形菜单模块
│
└── 内核资源目录
    ├── ubuntu22044/        # Ubuntu 22.04.4 内核文件
    │   ├── vmlinuz         # Linux 内核
    │   └── initrd          # 初始 RAM 磁盘
    ├── ubuntu24043/        # Ubuntu 24.04.3 内核文件
    └── ...
```

---

## 配置文件示例 (Configuration Example)

### nodes.yaml 极简示例

```yaml
nodes:
  - mac: "aa:bb:cc:dd:ee:ff"
    hostname: "XJ-DC2-R4090-001"  # 关键：自动推断网络模型和存储布局
    network_unified_naming: true
    os:
      version: "ubuntu22044"
      filesystem: "xfs"
    network:
      # 显式配置 bond0
      bond0:
        ip: "10.2.22.100"
        netmask: "255.255.255.192"
        gateway: "10.2.22.254"
      # IDC2 可选开启 Bond1，需手动配置路由
      bond1:
        enabled: true
        ip: "10.2.21.100"
        netmask: "255.255.255.192"
        routes:
          - to: "10.2.21.128/26"
            via: "10.2.21.62"
```

---

## 快速开始

请参阅 [QUICKSTART.md](./QUICKSTART.md) 获取详细的操作指南，包括 Excel 工具的使用方法。
