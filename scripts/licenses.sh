#!/usr/bin/env bash
# License checks. See compliance/README.md. Needs Docker, jq, curl and the network.
#   scripts/licenses.sh update         write the SBOM and the table in THIRD_PARTY_NOTICES.md
#   scripts/licenses.sh check          apply the policy, and fail if those files are out of date
#   scripts/licenses.sh image IMAGE [SBOM]  apply the policy to a built image; writes its SBOM
#   scripts/licenses.sh upstream       ask the models' and projects' pages if a license changed
set -euo pipefail
cd "$(dirname "$0")/.."
# Pinned by digest. Dependabot does not see these two: update them by hand.
SYFT=anchore/syft:v1.58.0@sha256:1be4f32a53fdf0e20751603b88a26853044648089a017cc5cad7f5778a9fda03
GRANT=anchore/grant:v0.8.1@sha256:8d6f61ec8223d65864e5933f73ed46abbe88845463beed01c86f042ad4a9f174
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT

# Fill in and correct licenses from compliance/curations.json.
# shellcheck disable=SC2016 # jq's variables, not the shell's
curate='
  def curate: ($c[0].concluded["\(.name | ascii_downcase)@\(.version)"].license) as $known
    | if $known then .licenses = [{expression: $known}]
      else .licenses = ((.licenses // []) | map(
        if .license.name then ($c[0].aliases[.license.name]) as $id
          | if $id then {license: {id: $id}} else . end
        else . end)) end;'

# Syft reads the two lockfiles and asks PyPI for the licenses uv.lock does not hold.
make_sbom() {
  mkdir -p "$work/src/server" "$work/src/client"
  cp server/uv.lock "$work/src/server/"
  cp client/package-lock.json "$work/src/client/"
  docker run --rm -v "$work/src:/src:ro" "$SYFT" scan dir:/src --quiet \
    --source-name pipecat-voice-assistant --enrich python \
    --override-default-catalogers python-package-cataloger,javascript-lock-cataloger \
    --output cyclonedx-json@1.6 >"$work/raw.json"
  # Without the parts that change from run to run, Syft's own guesses, and this project.
  jq --slurpfile c compliance/curations.json --slurpfile extra compliance/components.json "$curate"'
    del(.serialNumber, .metadata.timestamp)
    | .components |= (map(select((.purl // "") != "")
        | select(.name != "pipecat-voice-assistant" and .name != "voice-assistant-client")
        | del(.cpe, .properties) | curate) + $extra[0].components
        | sort_by(.name, .version, ."bom-ref"))
    | ([.components[]."bom-ref"]) as $refs
    | .dependencies |= (map(select(.ref | IN($refs[])) | .dependsOn |= (map(select(IN($refs[]))) | sort))
        | sort_by(.ref))' "$work/raw.json" >"$work/sbom.json"
}

license_of='[.licenses[]? | .expression // .license.id // .license.name] | unique | join(" OR ")'

# THIRD_PARTY_NOTICES.md with the table between its markers replaced.
make_notices() {
  jq -r '.components[] | select(.purl) | "| \(.name) | \(.version) | \(.purl | capture("pkg:(?<t>[a-z]+)").t) | \('"$license_of"') |"' \
    "$work/sbom.json" >"$work/packages"
  jq -r 'def p($n): [.properties[]? | select(.name == "pva:" + $n).value][0] // "";
    .components[] | select(.purl | not)
    | "| \(.name) | \(.version[:20]) | \('"$license_of"') | \(p("bundled-by")) | \(p("ships-in")) | \(p("license-text")) |"' \
    "$work/sbom.json" >"$work/extras"
  awk -v packages="$work/packages" -v extras="$work/extras" '
    /^<!-- begin:/ { print; file = /packages/ ? packages : extras
      while ((getline line < file) > 0) print line; skip = 1; next }
    /^<!-- end/ { skip = 0 }
    !skip' THIRD_PARTY_NOTICES.md >"$work/notices.md"
}

apply_policy() { # an SBOM, by its name in $work
  docker run --rm -v "$work:/sbom:ro" -v "$PWD/compliance/policy.yaml:/policy.yaml:ro" \
    "$GRANT" check "/sbom/$1" --config /policy.yaml --output json >"$work/result.json" || true
  jq -r '.run.targets[0].evaluation.findings.packages[] | select(.decision == "deny")
    | "DENIED  \(.name) \(.version): \([.licenses[]? | .id // .name] | unique | join(", ") | if . == "" then "no license found" else . end)"' \
    "$work/result.json" | sort -u
  jq -r '.run.targets[0].evaluation | "\(.status): \(.summary.packages | "\(.allowed) allowed, \(.denied) denied, \(.ignored) known exceptions")"' "$work/result.json"
  if ! jq -e '.run.targets[0].evaluation | .status == "compliant" and .summary.packages.total > 0' \
    "$work/result.json" >/dev/null; then
    echo "The license policy failed. What to do: compliance/README.md, \"When a check fails\"." >&2
    return 1
  fi
}

# A curated fact is about one version. An upgrade must not inherit it silently.
stale_curations() {
  jq -r --slurpfile c compliance/curations.json '
    [.components[] | select(.purl) | "\(.name | ascii_downcase)@\(.version)"] as $have
    | (($c[0].concluded | keys)
       + [.components[].properties[]? | select(.name == "pva:bundled-by").value] | unique)[]
    | select(IN($have[]) | not)' "$work/sbom.json" >"$work/stale"
  [[ ! -s $work/stale ]] && return
  echo "Reviewed by hand, but no longer locked at that version:" >&2
  sed 's/^/  /' "$work/stale" >&2
  echo "Look at the new version, then update curations.json or components.json." >&2
  return 1
}

update() {
  make_sbom
  make_notices
  cp "$work/sbom.json" compliance/sbom.cdx.json
  cp "$work/notices.md" THIRD_PARTY_NOTICES.md
}

check() {
  local failed=0
  make_sbom
  make_notices
  echo "--- license policy, on the lockfiles"
  # Grant judges packages. The hand-kept components are judged in AUDIT.md.
  jq '.components |= map(select(.purl))' "$work/sbom.json" >"$work/packages.json"
  apply_policy packages.json || failed=1
  echo "--- facts recorded by hand"
  stale_curations || failed=1
  while read -r file; do
    [[ -s $file ]] || { echo "Missing license text: $file" >&2; failed=1; }
  done < <(jq -r '.components[].properties[]? | select(.name == "pva:license-text").value
    | split(", ")[] | select(startswith("compliance/") or startswith("client/"))' "$work/sbom.json" | sort -u)
  echo "--- SBOM and notices are up to date"
  if ! diff -u compliance/sbom.cdx.json "$work/sbom.json" ||
    ! diff -u THIRD_PARTY_NOTICES.md "$work/notices.md"; then
    echo "Run scripts/licenses.sh update, look at what changed, and commit it." >&2
    failed=1
  fi
  return "$failed"
}

image() {
  local image=$1 out=${2:-image.cdx.json}
  echo "--- license files in $image"
  # Every Python package has its license text beside it or in compliance/licenses.
  docker run --rm -i --network none --entrypoint /app/server/.venv/bin/python "$image" - <<'PY'
import pathlib
import sys
from importlib.metadata import distributions

app = pathlib.Path("/app")
missing = [name for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "compliance/licenses/GPL-2.0.txt",
                             "client/dist/THIRD_PARTY_LICENSES.txt") if not (app / name).is_file()]
for package in distributions():
    name = package.metadata["Name"].lower()
    own = any(word in str(file).upper() for file in package.files or []
              for word in ("LICENSE", "LICENCE", "COPYING") if not str(file).endswith((".py", ".pyc")))
    if not own and not (app / "compliance/licenses" / f"{name}.txt").is_file():
        missing.append(f"license text for {name} {package.version}")
print("\n".join(f"MISSING  {item}" for item in missing) or "all present")
sys.exit(bool(missing))
PY
  echo "--- SBOM"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock "$SYFT" scan "docker:$image" \
    --quiet --output cyclonedx-json@1.6 >"$out"
  jq -r '[.components[] | .purl // empty | capture("pkg:(?<t>[a-z]+)").t] | group_by(.)
    | map("\(length) \(.[0])") | join(", ")' "$out"
  echo "--- license policy, on the Python packages in the image"
  # Debian's and Ubuntu's packages list every license of every source file, so an allow
  # list says nothing useful about them. They are in the SBOM, not in this check. Python
  # packages in dist-packages are theirs too: pip and uv never install there.
  jq --slurpfile c compliance/curations.json "$curate"'
    .components |= (map(select(.purl // "" | startswith("pkg:pypi/"))
        | select(any(.properties[]?; .value | startswith("/usr/lib/python3/dist-packages/")) | not)
        | curate))
    | del(.dependencies)' "$out" >"$work/image.json"
  apply_policy image.json
}

upstream() {
  local failed=0 kind id want got
  while IFS=$'\t' read -r kind id want; do
    if [[ $kind == huggingface ]]; then
      got=$(curl -fsSL --retry 3 "https://huggingface.co/api/models/$id" | jq -r '.cardData.license // "none"') || got=unreachable
    else
      got=$(curl -fsSL --retry 3 ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} \
        "https://api.github.com/repos/$id" | jq -r '.license.spdx_id // "none"') || got=unreachable
    fi
    if [[ $got == "$want" ]]; then echo "same     $id: $got"; else
      echo "CHANGED  $id: was $want, now $got"
      failed=1
    fi
  done < <(jq -r '[.components[].properties[]? | select(.name == "pva:watch").value] | unique[]
    | capture("(?<k>[a-z]+):(?<i>[^=]+)=(?<l>.+)") | [.k, .i, .l] | @tsv' compliance/components.json)
  return "$failed"
}

case ${1:-} in
  update | check | upstream) "$1" ;;
  image) image "${@:2}" ;;
  *) sed -n '2,6s/^# //p' "$0" >&2; exit 2 ;;
esac
