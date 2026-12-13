#!/usr/bin/env bash
# Read-only Jetson preflight. Usage: jetson_probe.sh user@host [service-pattern]
set -uo pipefail
TARGET="${1:?usage: jetson_probe.sh user@host [service-pattern]}"
PATTERN="${2:-}"
ssh -o BatchMode=yes -o ConnectTimeout=6 "$TARGET" PATTERN="$PATTERN" 'bash -s' <<'REMOTE'
sec() { printf "\n## %s\n" "$1"; }
sec "identity";   hostname; cat /proc/device-tree/model 2>/dev/null | tr -d '\0'; echo; uptime
sec "L4T / JetPack"; head -1 /etc/nv_tegra_release 2>/dev/null; dpkg-query -W -f='${Package} ${Version}\n' nvidia-jetpack 2>/dev/null || echo "nvidia-jetpack meta-package not installed"
sec "CUDA / TensorRT / cuDNN"
  (nvcc --version 2>/dev/null || /usr/local/cuda/bin/nvcc --version 2>/dev/null) | tail -1
  dpkg-query -W -f='${Package} ${Version}\n' 'tensorrt' 'libnvinfer*' 'libcudnn*' 2>/dev/null | sort -u | head -8
sec "Python stack"
  python3 - <<'PY' 2>/dev/null
import importlib
for m in ("cv2", "torch", "tensorrt", "ultralytics", "onnxruntime"):
    try:
        mod = importlib.import_module(m); v = getattr(mod, "__version__", "?")
        extra = ""
        if m == "cv2": extra = " cuda_devices=%d" % mod.cuda.getCudaEnabledDeviceCount()
        if m == "torch": extra = " cuda=%s" % mod.cuda.is_available()
        print(f"{m} {v}{extra}")
    except Exception as e:
        print(f"{m} -- {type(e).__name__}")
PY
sec "power";  sudo -n nvpmodel -q 2>/dev/null | head -2 || nvpmodel -q 2>/dev/null | head -2 || echo "nvpmodel: needs sudo"
  (sudo -n jetson_clocks --show 2>/dev/null | grep -E "^(CPU|GPU|EMC)" | head -4) || echo "jetson_clocks: needs sudo"
sec "disk";   df -h / | tail -1
sec "memory"; free -m | awk '/Mem|Swap/'
sec "thermal"; for z in /sys/devices/virtual/thermal/thermal_zone*/; do printf "%s %s°C\n" "$(cat $z/type)" "$(( $(cat $z/temp) / 1000 ))"; done 2>/dev/null
sec "tegrastats (3s)"; timeout 3.5 tegrastats --interval 1000 2>/dev/null | tail -3 || echo "tegrastats unavailable"
sec "containers"; docker ps --format '{{.Names}}  {{.Image}}  {{.Status}}' 2>/dev/null || echo "docker not available"
sec "services"
  if [ -n "$PATTERN" ]; then systemctl list-units --type=service --all --no-pager | grep -i "$PATTERN"; \
  else systemctl list-units --type=service --state=running --no-pager | grep -viE "systemd|dbus|ssh|network|udev|cron|getty|user@|polkit|rsyslog|snap|avahi|bluetooth|cups|gdm|accounts|wpa|ModemManager|NetworkManager" | head -20; fi
sec "cameras (v4l)"; ls /dev/video* 2>/dev/null || echo "no /dev/video*"
REMOTE
