#!/usr/bin/env bash
set -euo pipefail
kit="$RUNNER_TEMP/skillhub.tgz"
curl --retry 3 --max-time 60 -fsSL https://skillhub-1388575217.cos.ap-guangzhou.myqcloud.com/install/latest.tar.gz -o "$kit"
# SkillHub CLI 2026.8.5. Review new releases before changing this digest.
echo "3bbe2ba15ada2eb7a94a2b760fead83be5f4164ab28a6c8b0944dbc539f7e236  $kit" | sha256sum -c -
tar -xzf "$kit" -C "$RUNNER_TEMP" cli/skills_store_cli.py cli/skills_upgrade.py cli/version.json
cli="$RUNNER_TEMP/cli/skills_store_cli.py"
check_skill() {
  [[ "$1" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || return 1
  local dir="skills/$1"
  [[ -f "$dir/SKILL.md" && ! -L skills && ! -L "$dir" ]] || return 1
  [[ -z "$(find "$dir" -type l -print -quit)" ]] || return 1
  python3 "$cli" --skip-self-upgrade publish "$dir" --dry-run --json |
    python3 -c 'import json,sys
r=json.load(sys.stdin)
if not r["dryRun"] or r["slug"]!=sys.argv[1]: sys.exit("Skill slug does not match folder")
print("Validated",sys.argv[1],r["version"])' "$1"
}
if [[ $# == 0 ]]; then
  for dir in skills/*; do check_skill "${dir##*/}"; done
else
  check_skill "$1"
fi
