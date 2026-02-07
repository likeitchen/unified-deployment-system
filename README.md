# Unified Deployment System (UDS)

UDS 是一个专为大规模异构数据中心设计的自动化部署系统。它基于 PXE 和 Ubuntu Autoinstall 技术，通过**智能配置推断**和**动态模板生成**，实现了从裸金属到 GPU 集群的一键式交付。

核心设计哲学：**Convention over Configuration（约定优于配置）**。

---

## 核心特性 (Key Features)

### 1. 智能配置推断 (Intelligent Inference)
系统能够根据主机名（Hostname）自动推断硬件架构和配置需求，大幅减少人工维护成本：

#### A. 存储布局 (Storage Layout)
| 布局模式 | 识别规则 | 磁盘结构 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **phase1-a100** | Hostname 含 `DC1` & `A100` | `/dev/sda` (Sys) + 4x NVMe (Data) | 一期高性能计算 |
| **phase1-4090** | Hostname 含 `DC1` & `R4090` | `/dev/sda` (Sys) + `/dev/sdb` (Data) | 一期推理节点 |
| **phase2-4090** | Hostname 含 `DC2` & `R4090` | `/dev/sda` (Sys) + 2x NVMe (Data) | 二期标准节点 |

#### B. 网络模型 (Network Profiles)
无需手动填写复杂的网卡名称，系统自动根据机型加载网络模板：
- **全平台网卡名称兼容 (Universal Compatibility)**：
    - 针对不同内核版本（如 5.15 vs 6.x）导致网卡名称带后缀（如 `ens17f0` vs `ens17f0np0`）的问题，系统实现了通用的 **Match & Rename** 机制。
    - 生成的 Netplan 配置会自动注入 `match: name: <iface>*`，并将接口统一重命名为短名称（如 `ens17f0`）。
    - **优势**：用户只需在 Profile 中维护标准名称，无需关心底层 OS 差异。
- **Profile 自动匹配**：
    - `idc1-4090-g12`: `ens111f0np0`, `ens121f0np0` (Bond0)
    - `idc1-4090-g13`: `ens13f0np0`, `ens49f0np0` (Bond0)
    - `idc1-a100`: `ens81f0np0`, `ens81f1np1` (Bond0)
    - `idc2-4090`: `ens17f0`, `ens20f0` (Bond0) + `ens17f1`, `ens20f1` (Bond1)
- **NVLink 状态推断**：
    - 包含 `A100` -> **自动开启 (`true`)**
    - 包含 `4090` -> **自动关闭 (`false`)**

### 3. 动态模板引擎
使用 Jinja2 模板技术，结合**严谨的 YAML 生成策略**（无锚点/无别名），确保生成的 `user-data` 100% 兼容 Cloud-init。
- **文件系统灵活切换**：通过 `filesystem` 参数一键切换系统盘格式（xfs/ext4）。
- **网络自动化**：自动生成复杂的 Bond/VLAN/Route 配置（Netplan）。
- **GPU 驱动集成**：安装过程中自动注入 NVIDIA 驱动、CUDA 和 Fabric Manager。

### 3. 极简配置管理
所有节点信息统一维护在 `conf/nodes.yaml` 中，支持：
- **结构化网络配置**：清晰区分 `bond0` (业务) 和 `bond1` (存储/管理)。
- **MAC 地址绑定**
- **操作系统版本选择**
- **Root 密码加密策略**

---

## 系统架构 (Architecture)

```mermaid
graph TD
    A[conf/nodes.yaml] -->|Input| B(bin/uds.py)
    C[templates/user-data.template] -->|Template| B
    B -->|Inference| B1{Model/Storage/Network Profile}
    B1 -->|Hydrate| B2[Full Config]
    B2 -->|Generate| D[res/nodes/MAC/user-data]
    B2 -->|Generate| E[tftp/grub.cfg]
    F[Bare Metal Node] -->|PXE Boot| E
    F -->|HTTP Request| D
```

### 目录结构 (Directory Structure)

#### 1. 源码结构 (Source Code)
- `bin/`: 核心生成脚本 (`uds.py`)
- `conf/`: 节点配置文件 (`nodes.yaml`)
- `templates/`: Autoinstall 模板 (`user-data.template`, `grub.cfg` 等)
- `res/`: 静态资源构建目录
- `tftp/`: TFTP 引导文件构建目录

#### 2. 后端部署结构 (Backend Deployment)
生成的产物将部署到 PXE 服务器的以下标准目录：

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

## 配置参考 (Configuration Reference)

### nodes.yaml 极简示例

```yaml
nodes:
  - mac: "aa:bb:cc:dd:ee:ff"
    hostname: "XJ-DC2-R4090-001"  # 关键：自动推断网络模型和存储布局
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

请参阅 [QUICKSTART.md](./QUICKSTART.md) 获取详细的操作指南。
