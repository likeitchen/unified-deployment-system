#!/bin/bash
IFS=$'\n\t'

#—— 默认值设置 ——#
export NVIDIA_VERSION="${NVIDIA_VERSION:-560}"              # 驱动大版本
export CUDA_VERSION="${CUDA_VERSION:-12.6}"                 # CUDA 大版本
export INSTALL_FABRIC_MANAGER="${INSTALL_FABRIC_MANAGER:-false}"  # 是否安装 Fabric Manager (true/false)
export INSTALL_CUDNN="${INSTALL_CUDNN:-false}" # 是否安装 cuDNN (true/false)

#—— 版本映射 ——#
declare -A NVIDIA_SUBVERSIONS=(
  ["535"]="535.247.01"
  ["550"]="550.163.01"
  ["560"]="560.35.03"
  ["570"]="570.133.07"
  ["575"]="575.64.05"
  ["580"]="580.105.08"
  #["580"]="580.95.05"
)

declare -A CUDA_SUBVERSIONS=(
  ["12.1"]="12.1.0_530.30.02"
  ["12.2"]="12.2.0_535.54.03"
  ["12.3"]="12.3.0_545.23.06"
  ["12.4"]="12.4.1_550.54.15"
  ["12.5"]="12.5.0_555.42.02"
  ["12.6"]="12.6.0_560.28.03"
  ["12.8"]="12.8.0_570.86.10"
  ["12.9"]="12.9.0_575.51.03"
  ["13.0"]="13.0.0_580.65.06"
)

# CUDA 与 cuDNN 的版本映射
declare -A CUDA_CUDNN_SUBVERSIONS=(
  ["12.1"]="8.9.7.29"
  ["12.2"]="8.9.7.29"
  ["12.3"]="8.9.7.29"
  ["12.4"]="9.2.0.82"
  ["12.5"]="9.2.0.82"
  ["12.6"]="9.2.0.82"
  ["12.8"]="9.8.0.87"
)

#—— 下载源地址 ——#
BASE_URL="http://10.1.8.5/res/cxn"
NVIDIA_URL="${BASE_URL}/nvidia"
CUDA_URL="${BASE_URL}/cuda"
CUDNN_URL="${BASE_URL}/cudnn"
NETCARD_URL="${BASE_URL}/drive"

#—— 日志函数 ——#
log() { echo "[`date +'%F %T'`] $*"; }

#—— 各步骤函数 ——#
disable_nouveau() {
  log "禁用 nouveau 驱动…"
  {
    echo "blacklist nouveau"
    echo "options nouveau modeset=0"
  } | sudo tee /etc/modprobe.d/blacklist-nouveau.conf
  sudo update-initramfs -u
  log "nouveau 已禁用，请重启后继续安装。"
}

install_resources() {
  local work_dir="/home/user"
  
  # [CORE] 检测 Ubuntu 系统版本，支持 20.04、22.04 和 24.04 三版本
  # 使用 grep 过滤掉 "No LSB modules are available." 等警告信息
  local ubuntu_version
  ubuntu_version=$(lsb_release -rs 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' || echo "unknown")
  
  # [CORE] 版本合法性校验，支持 20.04、22.04、24.04
  # 如需扩展新版本，在此列表中追加即可
  if [[ "${ubuntu_version}" != "20.04" && "${ubuntu_version}" != "22.04" && "${ubuntu_version}" != "24.04" ]]; then
    log "错误：不支持的 Ubuntu 版本 '${ubuntu_version}'，仅支持 20.04、22.04 和 24.04"
    return 1
  fi
  
  log "检测到 Ubuntu ${ubuntu_version}，下载对应的 build-essential 资源包..."
  mkdir -p "${work_dir}"
  cd "${work_dir}"
  
  # [CORE] 动态构建下载 URL
  # BASE_URL 是基础路径（如 http://10.2.24.5/res），在脚本外层定义
  # 最终 URL 格式：http://10.2.24.5/res/build-essential/build-essential-24.04.tar.gz
  local resource_file="build-essential-${ubuntu_version}.tar.gz"
  local resource_url="${BASE_URL}/build-essential/${resource_file}"
  
  log "从 ${resource_url} 下载资源..."
  
  # [CORE] 下载资源文件并检查是否成功
  sudo wget -q "${resource_url}" -O "${resource_file}"
  if [ $? -ne 0 ]; then
    log "错误：资源文件下载失败，请检查 URL 和网络连接。"
    log "提示：确认服务器上存在 ${resource_url}"
    return 1
  fi
  
  # [CORE] 解压资源文件并检查是否成功（生成 build-essential-24.04/ 目录）
  sudo tar -zxf "${resource_file}"
  if [ $? -ne 0 ]; then
    log "错误：资源文件解压失败，请检查文件完整性。"
    return 1
  fi
  
  log "安装 .deb 依赖..."
  
  # [FIXED] 进入解压后的版本目录（deb 文件直接在此目录下，无 deb 子目录）
  cd "${work_dir}/build-essential-${ubuntu_version}/"
  
  # [CORE] 按照 cloud-init/autoinstall 环境验证过的可靠方式安装
  # 先安装所有 deb 包，然后重新安装 libc* 包以确保依赖优先级
  sudo dpkg -i ./*.deb && sudo dpkg -i ./libc*.deb
  
  log "Ubuntu ${ubuntu_version} 的 build-essential 资源包安装完成。"
  log "提示：如需清理安装包，可手动删除 ${work_dir}/${resource_file}"
}


download_and_extract_netcard() {
  local pkgs=(
      # ============== 4090机器专用驱动 (Mellanox 25G网卡) ==============
      "MLNX_OFED_LINUX-24.01-0.3.3.1-ubuntu20.04-x86_64.tgz"  # 4090机型Mellanox 25G网卡驱动(Ubuntu 20.04)
      "MLNX_OFED_LINUX-24.01-0.3.3.1-ubuntu22.04-x86_64.tgz"  # 4090机型Mellanox 25G网卡驱动(Ubuntu 22.04)
      
      # ============== A100服务器高速网卡驱动 ==============
      "MLNX_OFED_LINUX-5.8-6.0.4.2-ubuntu20.04-x86_64.tgz"    # A100服务器200G Mellanox网卡驱动(Ubuntu 20.04)
      "MLNX_OFED_LINUX-5.8-6.0.4.2-ubuntu22.04-x86_64.tgz"    # A100服务器200G Mellanox网卡驱动(Ubuntu 22.04)
      "bcm_231.1.162.1b.tar.gz"                               # A100服务器10G/25G Broadcom网卡驱动(全系统通用)
      
      # ============== A100服务器存储相关驱动 ==============
      "smartpqi_linux_drivers_v2.1.26-030.tgz"                # A100五舟服务器RAID卡驱动
                                                              # 关键：解决华为存储DPC协议在5.15.0-105-generic内核的兼容性问题
      # ============== DPC存储相关驱动 ==============
      "OceanStor-Pacific_8.2.0_Tools.tar.gz"                  # DPC存储依赖驱动
  )
  local work_dir="/home/user/tools"
  mkdir -p "${work_dir}"
  cd "${work_dir}"
  # 遍历数组中的每个包
  for pkg in "${pkgs[@]}"; do
      log "下载RAID以及网卡驱动：${pkg}"
      sudo wget -q "${NETCARD_URL}/${pkg}"
      log "${pkg} 下载完成"
  done
  log "下载并解压网卡驱动以及五舟A100 raid驱动：${pkg},处理完毕"
}

install_nvidia_driver() {
  local sub="${NVIDIA_SUBVERSIONS[$NVIDIA_VERSION]:-}"
  [[ -z "$sub" ]] && { log "不支持的 NVIDIA 版本：$NVIDIA_VERSION"; exit 1; }
  local runfile="NVIDIA-Linux-x86_64-${sub}.run"
  log "下载 NVIDIA 驱动：${runfile}"
  cd /home/user
  sudo wget -q "${NVIDIA_URL}/${runfile}"
  sudo chmod +x "${runfile}"
  log "安装 NVIDIA 驱动…"
  sudo ./"${runfile}" -s -q
  log "NVIDIA 驱动安装完成。"
  if [[ "$INSTALL_FABRIC_MANAGER" == "true" ]]; then
    local fab="nvidia-fabricmanager-${NVIDIA_VERSION}_${sub}-1_amd64.deb"
    log "下载并安装 Fabric Manager：${fab}"
    sudo wget -q "${NVIDIA_URL}/${fab}"
    sudo dpkg -i "${fab}"
    systemctl enable nvidia-fabricmanager.service || true
    systemctl start nvidia-fabricmanager.service || true
    log "Fabric Manager 安装完成。"
  else
    log "跳过 Fabric Manager 安装。"
  fi
}

install_cuda_toolkit() {
  local sub="${CUDA_SUBVERSIONS[$CUDA_VERSION]:-}"
  [[ -z "$sub" ]] && { log "不支持的 CUDA 版本：$CUDA_VERSION"; exit 1; }
  local runfile="cuda_${sub}_linux.run"
  log "下载 CUDA Toolkit：${runfile}"
  cd /home/user
  sudo wget -q "${CUDA_URL}/${runfile}"
  sudo chmod +x "${runfile}"
  log "安装 CUDA Toolkit…"
  sudo ./"${runfile}" --silent --toolkit --override
  log "CUDA 安装完成。"
  # 安装 cuDNN
  if [[ "$INSTALL_CUDNN" == "true" ]]; then
    log "开始安装 cuDNN..."
    local cuda_cudnn_subversion=${CUDA_CUDNN_SUBVERSIONS[$CUDA_VERSION]:-}
    if [[ -z "$cuda_cudnn_subversion" ]]; then
      log "错误：未找到适配 CUDA $CUDA_VERSION 的 cuDNN 版本"
      return 1
    fi

    # 提取 CUDA 版本的大版本号（如 12.6 提取为 12）
    local cuda_major_version=$(echo "$CUDA_VERSION" | cut -d '.' -f1)

    # 构建 cuDNN 文件名
    local cudnn_file="cudnn-linux-x86_64-${cuda_cudnn_subversion}_cuda${cuda_major_version}-archive.tar.xz"
    local cudnn_url="${CUDNN_URL}/${cudnn_file}"

    log "下载 cuDNN 包: ${cudnn_file}"
    sudo wget -q "${cudnn_url}"
    if [ $? -ne 0 ]; then
      log "下载失败：${cudnn_url}，请检查网络连接或文件路径。"
      return 1
    fi

    log "解压 cuDNN 包..."
    sudo tar -xvf "${cudnn_file}"
    if [ $? -ne 0 ]; then
      log "解压 cuDNN 包失败，请检查文件完整性。"
      return 1
    fi

    # 获取解压后的目录名
    local cudnn_extracted_dir=$(ls -d "/home/user/cudnn-linux-x86_64-${cuda_cudnn_subversion}_cuda${cuda_major_version}-archive")

    # 进入解压后的目录
    cd "${cudnn_extracted_dir}" || { log "进入目录失败"; return 1; }

    log "安装 cuDNN 头文件和库文件..."
    sudo cp -r include/cudnn*.h /usr/local/cuda/include/
    sudo cp -r lib64/libcudnn* /usr/local/cuda/lib64/
    sudo chmod a+r /usr/local/cuda/include/cudnn*.h /usr/local/cuda/lib64/libcudnn*

    log "cuDNN ${cuda_cudnn_subversion} 安装完成。"
  else
    log "cuDNN 安装被禁用，跳过..."
  fi
}

configure_env() {
  log "配置环境变量…"
  sudo tee /etc/profile.d/cuda.sh << 'EOF'
export PATH=/usr/local/cuda/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH
EOF
  log "环境变量配置完成。"
}

verify_install() {
  log "验证 NVIDIA 驱动："
  sudo nvidia-smi || log "nvidia-smi 调用失败"
}

# 创建 nvidia-persistenced 服务文件
create_persistence_service() {
  echo "正在创建 nvidia-persistenced 服务文件..."
  cat <<EOF | sudo tee /etc/systemd/system/nvidia-persistenced.service > /dev/null
[Unit]
Description=NVIDIA Persistence Daemon
After=network.target

[Service]
Type=forking
PIDFile=/var/run/nvidia-persistenced/nvidia-persistenced.pid
ExecStart=/usr/bin/nvidia-persistenced --verbose
Restart=always
RestartSec=10
TimeoutSec=300
ExecStopPost=/bin/rm -rf /var/run/nvidia-persistenced/*

[Install]
WantedBy=multi-user.target
EOF

  if [ $? -ne 0 ]; then
      echo "创建服务文件失败。" >&2
      exit 1
  fi
  echo "服务文件已创建。"
}

disable_nvidia_gsp_simple() {
  echo "正在创建 GSP 禁用配置文件..."
  {
      echo "options nvidia NVreg_EnableGpuFirmware=0"
  } | sudo tee /etc/modprobe.d/nvidia-gsp.conf > /dev/null
  echo "配置文件已创建，请重启系统或重新加载 NVIDIA 模块以生效。"
}

disable_auto_updates() {
  log "禁用自动更新相关服务和配置..."

  # 关闭 systemd 自动更新服务
  systemctl stop unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service 
  systemctl disable unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service

  # 修改 apt 配置，彻底禁止自动升级行为

  sudo tee /etc/apt/apt.conf.d/10periodic > /dev/null << 'EOF'
APT::Periodic::Update-Package-Lists "0";
APT::Periodic::Download-Upgradeable-Packages "0";
APT::Periodic::AutocleanInterval "0";
EOF

  sudo tee /etc/apt/apt.conf.d/20auto-upgrades > /dev/null << 'EOF'
APT::Periodic::Update-Package-Lists "0";
APT::Periodic::Unattended-Upgrade "0";
EOF

  # 冻结内核相关的元包
  apt-mark hold linux-generic linux-image-generic linux-headers-generic
  
  # 同时冻结当前使用的实际内核版本（可通过 uname 获取）
  KERNEL_VERSION=$(uname -r | sed 's/-generic//')
  apt-mark hold linux-image-${KERNEL_VERSION}-generic \
                 linux-headers-${KERNEL_VERSION}-generic \
                 linux-modules-${KERNEL_VERSION}-generic \
                 linux-modules-extra-${KERNEL_VERSION}-generic

  log "当前内核版本已冻结为: ${KERNEL_VERSION}-generic"
  log "自动更新服务与配置均已禁用完成。"
}

add_sudo_nopasswd() {
  echo "user ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/user
  sudo chmod 0440 /etc/sudoers.d/user
}

main() {
  disable_nouveau
  install_resources
  download_and_extract_netcard
  install_nvidia_driver
  install_cuda_toolkit
  configure_env
  verify_install
  create_persistence_service
  disable_nvidia_gsp_simple
  disable_auto_updates
  add_sudo_nopasswd
  log "所有组件安装以及系统优化配置执行完毕！"
}

main "$@"
