# Hermes sandbox start, EXPERIMENTAL (docs/OPENSHELL.md). HERMES_HOME is the deftfolk-hermes-data volume, shared with
# the Temporal worker in pod deftfolk (the board). Personas, skills and scripts stay read-only: each profile's
# SOUL.md, skills/ and scripts/ are symlinks into the crew pack mount (D-95), never copies. Each profile's .env
# gets the model key placeholder and the sandbox's Mattermost address; `deftfolk openshell rollback hermes`
# removes the symlinks and `deftfolk configure` writes the real values back for the container.
set -eu
H=/var/lib/hermes C=/opt/deftfolk-crew
export HERMES_KANBAN_HOME="$H/board"  # D-150: the board folder, as in the pod (deftfolk up lays it out)
for p in "$H"/profiles/*/; do
  r=$(basename "$p")
  [ -f "$C/personas/$r/SOUL.md" ] && ln -sfn "$C/personas/$r/SOUL.md" "$p/SOUL.md"
  for d in skills scripts; do
    [ -d "$C/$d/$r" ] && { rm -rf "$p/$d" 2>/dev/null || true; ln -sfn "$C/$d/$r" "$p/$d"; }
  done
  [ -d "$C/scripts/common" ] && { rm -rf "$p/common" 2>/dev/null || true; ln -sfn "$C/scripts/common" "$p/common"; }
  if [ -f "$p/.env" ]; then
    sed -e "s|^DEFTFOLK_MODEL_API_KEY=.*|DEFTFOLK_MODEL_API_KEY=$DEFTFOLK_MODEL_API_KEY|" \
        -e "s|^MATTERMOST_URL=.*|MATTERMOST_URL=$MATTERMOST_URL|" "$p/.env" > "$p/.env.new" && mv "$p/.env.new" "$p/.env"
  fi
done
rm -f "$H/gateway.pid" "$H/gateway.lock" "$H/gateway.sock"
exec hermes gateway run
