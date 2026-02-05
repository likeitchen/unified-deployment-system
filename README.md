# Unified Deployment System - Quick Start

This project automates the generation of PXE boot configurations and autoinstall user-data for Ubuntu servers.

## Quick Start

### 1. Requirements
- Python 3.x
- `pip install -r requirements.txt`

### 2. Configuration
Edit `conf/nodes.yaml` to define your nodes.
Key fields:
- `mac`: Target machine MAC address.
- `storage_layout`: Disk layout strategy. Available options:
  - `phase2-4090`: sda (system), nvme0n1, nvme1n1 (Default).
  - `phase1-4090`: sda (system), sdb.
  - `phase1-a100`: sda (system), nvme0n1..nvme3n1.
- `gpu.nvlink`: Enable (`true`) or disable (`false`) Fabric Manager.

### 3. Generate Configurations
Run the generator script from the project root:
```bash
python3 bin/pxe_gen.py
```
This will generate:
- `user-data` files in the configured resource directory (default: `/usr/share/nginx/html/res`)
- `grub.cfg` in the TFTP directory (default: `/var/lib/tftpboot`)

### 4. Deploy
Boot the target machine via PXE. It will automatically fetch the configuration and install the OS.

---
For detailed project documentation, architecture, and advanced configuration, please refer to [PROJECT_DETAILS.md](PROJECT_DETAILS.md).
