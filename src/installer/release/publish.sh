#!/bin/bash
# Выкладывает большой файл в Releases без входа на сайт: части по 90 МБ едут временной веткой,
# GitHub Actions склеивает их, сверяет SHA-256, создаёт релиз, потом ветка удаляется.
# Запуск из Git Bash: publish.sh ТЕГ ФАЙЛ НАЗВАНИЕ ОПИСАНИЕ [--prerelease | --latest]
set -euo pipefail
tag=$1 file=$2 title=$3 notes=$4 kind=${5:---latest}
name=$(basename "$file"); branch="release-upload-$tag"
sha=$(sha256sum < "$file" | cut -d' ' -f1)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
git init -q -b "$branch" "$tmp"; cd "$tmp"
git config user.name Krispy; git config user.email 282846024+Krispyu@users.noreply.github.com
git config core.autocrlf false; git config core.compression 0
git remote add origin https://Krispyu@github.com/Krispyu/Jarvis.git
split -b 90M "$file" part-; mkdir -p .github/workflows
cat > .github/workflows/release.yml <<Y
name: release
on:
  push:
    branches: ["$branch"]
permissions:
  contents: write
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: |
          cat part-* > "$name"
          echo "$sha  $name" | sha256sum -c
          gh release create "$tag" "$name" --target main --title "$title" --notes "$notes" $kind
        env:
          GH_TOKEN: \${{ github.token }}
Y
git add -A; git commit -qm "Временная ветка: релиз $tag"
git push -q origin "$branch"
url="https://github.com/Krispyu/Jarvis/releases/download/$tag/$name"
for _ in $(seq 40); do
  sleep 10
  if curl -sfIL -o /dev/null "$url"; then ok=1; break; fi
done
git push -q origin --delete "$branch"
[ "${ok:-}" ] && echo "Готово: $url  $sha" || { echo "Релиз $tag не появился, смотри вкладку Actions"; exit 1; }
