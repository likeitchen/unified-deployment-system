# 快速开始 (Quick Start Guide)

本指南将帮助你快速使用 Unified Deployment System (UDS) 生成部署所需的 PXE 配置文件。

## 前置要求
- Python 3.10+
- 依赖库：Jinja2、PyYAML、passlib（生成器）；pandas、openpyxl（Excel 工具）
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install -r requirements.txt
  python -m pip install pandas openpyxl
  ```

---

## 后端目录准备 (Backend Setup)
在生产环境中运行生成器前，请确保 PXE 服务器已建立如下标准目录结构：

1. **Nginx 根目录** (`/usr/share/nginx/html`):
   - 存放 ISO 镜像 (e.g., `ubuntu-22.04.4-live-server-amd64.iso`)
   - 存放生成的静态资源 (`res/`):
     - `res/nodes/`: 生成的节点配置
     - `res/nvidia/`: GPU 驱动
     - `res/build-essential/`: 离线编译依赖
     - `res/cuda/`: CUDA Toolkit

2. **TFTP 根目录** (`/var/lib/tftpboot`):
   - 存放内核文件 (`ubuntu22044/vmlinuz` 等)
   - 存放 UEFI 引导文件 (`grubx64.efi`, `grub.cfg`)
   - 存放 Legacy BIOS 引导文件 (`pxelinux.0`, `pxelinux.cfg/`)

确保运行 `uds.py` 的用户对上述目录具有写入权限。

---

## 自动化 Inventory 管理 (Excel Import)

针对大规模批量上架场景，建议使用 Excel 工具快速生成配置文件。

### 1. 极速上手
```bash
# 1. 生成模板 (含示例数据和详细备注)
python bin/excel_to_nodes.py --template

# 2. 编辑 inventory_template.xlsx (填入 MAC/IP/Hostname)

# 3. 转换生成 yaml
python bin/excel_to_nodes.py -i inventory_template.xlsx -o conf/nodes.yaml
```

### 2. 关键列填写指南
- **Variant**: 仅针对 DC1 4090 机型。留空=G13(默认), 填`g12`=旧款网卡。
- **Bond1**: DC2 节点需填 `bond1_enabled=true` 并填写 IP/路由；DC1 节点留空即可。
- **NVLink**: 通常留空自动推断(A100=开, 4090=关)；如需强制干预可填 `true/false`。

---

## 5 分钟上手

### 1. 配置节点信息 (极简模式)

得益于**智能推断**特性，你不再需要手动填写繁琐的网卡名称（如 `ens111f0np0`）。只需编辑 `conf/nodes.yaml`，关注 IP 和主机名即可。

**示例：配置一台 IDC2 的 4090 节点**

```yaml
nodes:
  - mac: "00:11:22:33:44:55"
    hostname: "XJ-DC2-R4090-001"  # 系统自动识别为 IDC2-4090 机型
    network_unified_naming: true
    os:
      version: "ubuntu22044"      # 只需指定版本，系统自动映射 ISO (无需手动填写 iso_name)
      filesystem: "xfs"           # 推荐：xfs (高性能)
    network:
      # --- 主业务网 (Bond0) ---
      # 显式结构：直接定义 bond0 配置
      bond0:
        ip: "10.2.22.242"
        netmask: "255.255.255.192"
        gateway: "10.2.22.254"
      
      # --- 存储/管理网 (Bond1) ---
      # IDC2 特有：需开启开关并手动配置静态路由
      bond1:
        enabled: true
        ip: "10.2.21.5"
        netmask: "255.255.255.192"
        routes:
          - to: "10.2.21.128/26"
            via: "10.2.21.62"
```

### 2. 生成配置文件
运行核心生成器脚本。你可以指定输出目录以便于测试或直接部署到生产环境。

**测试模式（生成到本地目录）：**
```bash
# 创建输出目录
mkdir -p output/res output/tftp

# 运行生成器
python bin/uds.py \
  --output-res-dir ./output/res \
  --output-tftp-dir ./output/tftp \
  --server-ip 10.2.24.5
```

**生产模式（部署到 Nginx/TFTP 目录）：**
```bash
python bin/uds.py \
  --output-res-dir /usr/share/nginx/html/res \
  --output-tftp-dir /var/lib/tftpboot
```

### 3. 验证生成结果
检查生成的 `user-data` 文件，确认配置是否符合预期：
```bash
# 查看生成的 user-data（netplan 内容以 base64 写入）
cat output/res/nodes/00-11-22-33-44-55/user-data
```
**检查点：**
- **网卡名称**：确认是否已自动填充为 `ens17f0/ens20f0` (针对 IDC2)。
- **路由规则**：如果开启了 Bond1，确认 user-data 中是否包含你手动配置的 `routes` 片段。
- **YAML 格式**：如需验证 Netplan 细节，解码 `FINAL_NETPLAN_YAML_BASE64` 后检查无锚点。

---

## 进阶特性 (Advanced Features)

### 1. 动态 User-Data URL (支持多期项目共存)
系统会自动根据 `--output-res-dir` 参数动态生成 `grub.cfg` 中的 `user-data` URL，完美支持多期项目使用不同目录的场景。

**逻辑说明：**
- **默认模式**：未指定或使用默认路径时，URL 指向 `/res/nodes/...`
- **一期项目**：`--output-res-dir /usr/share/nginx/html/res/cxn` -> URL 指向 `/res/cxn/nodes/...`
- **二期项目**：`--output-res-dir /usr/share/nginx/html/res` -> URL 指向 `/res/nodes/...`

**注意**：`--output-res-dir` 必须位于 Nginx 的 Web 根目录（`/usr/share/nginx/html`）之下，否则系统会降级回退到默认路径并发出警告。

### 2. ISO 镜像自动映射
在 `conf/nodes.yaml` 中，你只需指定简短的 `version`（如 `ubuntu22044`），系统会自动映射到对应的完整 ISO 文件名（如 `ubuntu-22.04.4-live-server-amd64.iso`）。这消除了手动维护 ISO 文件名的繁琐工作。

支持的版本映射：
- `ubuntu20046` -> `ubuntu-20.04.6-live-server-amd64.iso`
- `ubuntu22044` -> `ubuntu-22.04.4-live-server-amd64.iso`
- `ubuntu22045` -> `ubuntu-22.04.5-live-server-amd64.iso`
- `ubuntu24043` -> `ubuntu-24.04.3-live-server-amd64.iso`

---

## 常见场景 (Scenarios)

### 场景 A：IDC1 4090 G12 机型
默认情况下，IDC1 4090 会被识别为 G13 机型（网卡为 `ens13...`）。如果是 G12 机型（网卡为 `ens111...`），需要显式指定 `variant`。

**修改 `conf/nodes.yaml`：**
```yaml
  - mac: "..."
    hostname: "XJ-DC1-R4090-002"
    variant: "g12"  # 显式指定 G12 变体
    # ...
```

### 场景 B：切换系统盘文件系统
业务部门要求根分区必须使用 `ext4` 以兼容旧版监控工具：

**修改 `conf/nodes.yaml`：**
```yaml
    os:
      filesystem: "ext4"  # 默认为 xfs
```

### 场景 C：自定义 Bond 参数
虽然 Profile 提供了默认的 Bond 参数（如 `lacp-rate: fast`），你仍可以在 `nodes.yaml` 中覆盖它。

```yaml
    network:
      bond0:
        parameters:
          mode: "active-backup"  # 覆盖默认的 802.3ad
```

### 场景 D：关闭统一命名 (使用原始网卡名)
当需要完全按硬件原生网卡名称下发配置时，可显式关闭统一命名。

**修改 `conf/nodes.yaml`：**
```yaml
  - mac: "..."
    hostname: "XJ-DC1-R4090-002"
    network_unified_naming: false
```

---

## 故障排查 (Troubleshooting)

- **Q: 生成的配置里没有 Bond1？**
  - A: 检查 `hostname` 是否包含 `DC2`。只有 IDC2 模型才支持 Bond1。同时确保在 `nodes.yaml` 中设置了 `bond1: { enabled: true }`。

- **Q: 静态路由没有生效？**
  - A: 路由注入是绑定在 `Network Profile` 中的。确保你的节点被正确识别为 `idc2-4090` 模型。

- **Q: 安装过程中报错 YAML 解析错误？**
  - A: 我们已升级生成器，强制禁用 YAML 锚点/别名。请确保使用最新的 `bin/uds.py` 生成配置。

- **Q: 自动安装被中断，进入语言选择界面？**
  - A: 通常是因为 `user-data` 文件无法访问 (404 Error)。请检查 Nginx 日志，并确保使用了最新的 `uds.py`，它能自动根据 `--output-res-dir` 生成正确的 URL 路径。
