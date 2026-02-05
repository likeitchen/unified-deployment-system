# 快速开始 (Quick Start Guide)

本指南将帮助你快速使用 Unified Deployment System (UDS) 生成部署所需的 PXE 配置文件。

## 前置要求
- Python 3.8+
- 依赖库：`jinja2`, `pyyaml`
  ```bash
  pip install jinja2 pyyaml
  ```

---

## 5 分钟上手

### 1. 配置节点信息
编辑 `conf/nodes.yaml`，添加你的机器信息。只需关注基础网络和命名，**高级配置（存储、NVLink）将自动推断**。

```yaml
nodes:
  - mac: "00:11:22:33:44:55"
    hostname: "XJ-DC2-R4090-001"  # 系统将自动识别为二期4090配置
    os:
      version: "ubuntu22044"
      filesystem: "xfs"          # 推荐：xfs (高性能) 或 ext4 (通用)
    network:
      # 配置你的管理网口
      installer_iface: "eth0"
      bond0:
        enabled: true
        ip: "10.0.0.10"
        # ...
```

### 2. 生成配置文件
运行核心生成器脚本。你可以指定输出目录以便于测试或直接部署到生产环境。

**测试模式（生成到本地目录）：**
```bash
# 创建输出目录
mkdir -p output/res output/tftp

# 运行生成器
python bin/pxe_gen.py \
  --output-res-dir ./output/res \
  --output-tftp-dir ./output/tftp \
  --server-ip 10.2.24.5
```

**生产模式（部署到 Nginx/TFTP 目录）：**
```bash
python bin/pxe_gen.py \
  --output-res-dir /usr/share/nginx/html/res \
  --output-tftp-dir /var/lib/tftpboot
```

### 3. 验证生成结果
检查生成的 `user-data` 文件，确认配置是否符合预期：
```bash
# 查看生成的 user-data
cat output/res/nodes/00-11-22-33-44-55/user-data
```
**检查点：**
- `storage` 块是否包含正确的磁盘（如 nvme0n1, nvme1n1）。
- `fstype` 是否为你设置的 `xfs` 或 `ext4`。
- `late-commands` 中的 `INSTALL_FABRIC_MANAGER` 是否正确（A100=true, 4090=false）。

---

## 常见场景 (Scenarios)

### 场景 A：需要强制开启 NVLink（非 A100 机器）
如果某台 4090 机器改装了 NVLink，或者你需要强制测试该功能：

**修改 `conf/nodes.yaml`：**
```yaml
    gpu:
      # ...
      nvlink: true  # 显式覆盖，强制开启
```

### 场景 B：切换系统盘文件系统
业务部门要求根分区必须使用 `ext4` 以兼容旧版监控工具：

**修改 `conf/nodes.yaml`：**
```yaml
    os:
      filesystem: "ext4"  # 默认为 xfs
```

### 场景 C：新增一种全新的机型
目前不支持该机型的主机名自动推断？
1. 修改 `bin/pxe_gen.py` 中的 `infer_storage_layout` 函数，添加新的匹配逻辑。
2. 修改 `templates/user-data.template`，在 Storage 部分添加对应的 `{% elif %}` 分支。

---

## 故障排查 (Troubleshooting)

- **Q: 生成的配置里没有 NVMe 盘？**
  - A: 检查 `hostname` 是否正确。系统依赖 Hostname 中的 `DC1`/`DC2` 和 `A100`/`R4090` 关键字来判断。如果 Hostname 不规范，将回退到默认配置。

- **Q: 安装过程中报错 "curtin: error: ... filesystem"？**
  - A: 检查 `nodes.yaml` 中的 `filesystem` 字段是否拼写正确（只能是 `xfs`, `ext4`, `btrfs` 等合法 Linux 文件系统名称）。
