#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# The XML is the unmodified repo manifest -r from run 50763240201.
set -euo pipefail
test "$GITHUB_EVENT_NAME" = workflow_dispatch
test "$GITHUB_REPOSITORY" = OgayCn/Kernel-Action
test "$GITHUB_REF" = refs/heads/test/houji-kmi-audit
cd "$GITHUB_WORKSPACE"
echo "7eb47ec375068d1938dcc62a5765c421997ed36923d10a49a732d301cd3ad922  $AUDIT/manifest.xml" | sha256sum -c -
echo "3236343756810fd08e639f6abb31e6628dc2682cb21de2189d912695e60734ea  $AUDIT/device.fragment" | sha256sum -c -
sudo apt-get -qq update
sudo apt-get install -y --no-install-recommends ccache python3 git curl build-essential libssl-dev bison flex libelf-dev dwarves
mkdir git-repo
curl -fsSL --retry 3 https://storage.googleapis.com/git-repo-downloads/repo -o git-repo/repo
echo 'd5a78beb87231cadcab6cf40a4db7ea563db70e67a21c249c99090fed6b448a7  git-repo/repo' | sha256sum -c -
chmod +x git-repo/repo
pin=784e16f3aa941ca3564d823cc686017a161621a1
mkdir "$CONFIG"
cd "$CONFIG"
repo="$GITHUB_WORKSPACE/git-repo/repo"
"$repo" init --depth=1 -u https://android.googlesource.com/kernel/manifest \
    -b common-android14-6.1-lts --repo-rev=v2.16
test "$(git -C .repo/repo rev-parse HEAD)" = "$pin"
cp "$AUDIT/manifest.xml" .repo/manifests/houji-audit.xml
"$repo" sync -m houji-audit.xml --no-manifest-update -c -j4 --no-tags --fail-fast
test "$(git -C common rev-parse HEAD)" = "$ACK_COMMIT"
test "$(git -C build/kernel rev-parse HEAD)" = "$KLEAF_COMMIT"
python3 -B "$AUDIT/preflight.py" --projects-only "$PWD" "$AUDIT/manifest.xml"
