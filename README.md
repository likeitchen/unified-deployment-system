# Unified Deployment System (UDS)

UDS 是一个专为大规模异构数据中心设计的自动化部署系统。它基于 PXE 和 Ubuntu Autoinstall 技术，通过**智能配置推断**和**动态模板生成**，实现了从裸金属到 GPU 集群的一键式交付。

核心设计哲学：**Convention over Configuration（约定优于配置）**。

---

## 核心特性 (Key Features)

### 1. 智能配置推断 (Intelligent Inference)
系统能够根据主机名（Hostname）自动推断硬件架构和配置需求，大幅减少人工维护成本：
- **存储布局推断**：
    - `...-A100-...` -> **Phase1 A100** (sda + 4x NVMe)
    - `...-R4090-...` (DC1) -> **Phase1 4090** (sda + sdb)
    - `...-R4090-...` (DC2) -> **Phase2 4090** (sda + 2x NVMe)
- **NVLink 状态推断**：
    - 包含 `A100` -> **自动开启 (`true`)**
    - 包含 `4090` -> **自动关闭 (`false`)**
    - *支持在 `nodes.yaml` 中显式覆盖*

### 2. 动态模板引擎
使用 Jinja2 模板技术，根据 `nodes.yaml` 中的元数据动态渲染 `user-data`：
- **文件系统灵活切换**：通过 `filesystem` 参数一键切换系统盘格式（xfs/ext4）。
- **网络自动化**：自动生成复杂的 Bond/VLAN/Route 配置（Netplan）。
- **GPU 驱动集成**：安装过程中自动注入 NVIDIA 驱动、CUDA 和 Fabric Manager。

### 3. 极简配置管理
所有节点信息统一维护在 `conf/nodes.yaml` 中，支持：
- MAC 地址绑定
- 静态 IP/Bond 配置
- 操作系统版本选择
- Root 密码加密策略

---

## 系统架构 (Architecture)

```mermaid
graph TD
    A[conf/nodes.yaml] -->|Input| B(bin/pxe_gen.py)
    C[templates/user-data.template] -->|Template| B
    B -->|Generate| D[res/nodes/MAC/user-data]
    B -->|Generate| E[tftp/grub.cfg]
    F[Bare Metal Node] -->|PXE Boot| E
    F -->|HTTP Request| D
```

### 目录结构
- `bin/`: 核心生成脚本 (`pxe_gen.py`)
- `conf/`: 节点配置文件 (`nodes.yaml`)
- `templates/`: Autoinstall 模板 (`user-data.template`, `grub.cfg` 等)
- `res/`: 生成的 HTTP 资源目录（包含 `user-data`）
- `tftp/`: 生成的 TFTP 引导文件
- `os_init.sh`: 系统初始化脚本（驱动安装等）

---

## 配置参考 (Configuration Reference)

### nodes.yaml 示例

```yaml
nodes:
  - mac: "aa:bb:cc:dd:ee:ff"
    hostname: "XJ-DC1-A100-001"  # 关键：用于推断 A100 存储和 NVLink
    os:
      version: "ubuntu22044"
      filesystem: "xfs"          # 仅影响根分区(/)的文件系统类型
      # type: "minimal" 或 "server"
      type: "server"
    network:
      # ... 网络配置 ...
    gpu:
      nvidia_version: "575"
      cuda_version: "12.9"
      # nvlink: true             # 可选：显式指定可覆盖自动推断逻辑
```

### 存储布局详解 (Storage Layouts)

系统目前内置三种标准存储模板，由 `bin/pxe_gen.py` 自动选择：

| 布局名称 (Layout) | 匹配规则 (Hostname) | 磁盘结构 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **phase1-a100** | 包含 `DC1` & `A100` | `/dev/sda` (Sys) + 4x NVMe (Data) | 一期 A100 高性能计算节点 |
| **phase1-4090** | 包含 `DC1` & `R4090` | `/dev/sda` (Sys) + `/dev/sdb` (Data) | 一期 4090 推理节点 |
| **phase2-4090** | 包含 `DC2` & `R4090` | `/dev/sda` (Sys) + 2x NVMe (Data) | 二期 4090 标准节点 |

---

## 快速开始

请参阅 [QUICKSTART.md](./QUICKSTART.md) 获取详细的操作指南。
