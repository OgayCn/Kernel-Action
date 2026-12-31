#!/usr/bin/env bash
# 从小米公开的显示设备树取小米 14 的显示控制器目录和 N3 屏参数，改成能放进 7.3 设备树的形式。用法：fetch.sh <输出目录>
# 只改标签和父节点：官方标签与 7.3 自带的显示节点重名，父节点换成一个不会自动创建设备的容器
set -euo pipefail
C=fade75a43279e91a83060a68612d872ab2dcc086 # vendor_qcom_proprietary_display-devicetree 的 shennong-u-oss，提交说明写明小米 14 与 14 Pro 共用
o=$1; mkdir -p "$o"
for f in pineapple-sde-common dsi-panel-n3-42-0d-0a-dsc-cmd dsi-panel-n3-42-0d-0a-dsc-cmd-common; do
  curl -fsSL --retry 5 --retry-all-errors "https://raw.githubusercontent.com/MiCode/vendor_qcom_proprietary_display-devicetree/$C/display/$f.dtsi" |
    sed -E 's/(^|[^,A-Za-z0-9_])mdss_mdp(:|\b)/\1sde_mdp\2/g; s/(^|[^,A-Za-z0-9_])mdss_dsi([01])(:|\b)/\1sde_ctrl\2\3/g; s/(^|[^,A-Za-z0-9_])mdss_dsi_phy([01])(:|\b)/\1sde_phy\2\3/g; s/&soc \{/\&sde_holder {/' > "$o/$f.dtsi"
done
grep -q '^&sde_holder {' "$o/pineapple-sde-common.dtsi"; grep -q 'sde_mdp: qcom,mdss_mdp@ae00000' "$o/pineapple-sde-common.dtsi"; grep -q '^&sde_mdp {' "$o/dsi-panel-n3-42-0d-0a-dsc-cmd.dtsi"
if grep -nE '&mdss_|&soc|(^|[^,A-Za-z0-9_])mdss_(mdp|dsi)[a-z0-9_]*:' "$o"/*.dtsi; then echo '::error::还有没有转换的标签'; exit 1; fi
