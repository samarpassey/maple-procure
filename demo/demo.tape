# Recording script for the README demo. Regenerate with:
#
#   vhs demo/demo.tape
#
# Every command below runs against the deployed service using the published
# read-only token, so the recording can be reproduced by anyone.

Output docs/demo.gif
Output docs/demo.mp4

Set Shell bash
Set FontSize 15
Set Width 1360
Set Height 760
Set Padding 24
Set Framerate 12
Set TypingSpeed 25ms
Set Theme "Catppuccin Mocha"

Hide
Type `export PS1="$ " && clear && cd "$(git rev-parse --show-toplevel)"`
Enter
Show

Sleep 1s

Type `# MapleProcure: an MCP server over Canada's public procurement data.`
Enter
Type `# Deployed, and the read-only token it uses is published on purpose.`
Enter
Sleep 2s

# --- 1. it is actually up -----------------------------------------------
Type `curl -s https://maple-procure.onrender.com/version | jq -c`
Enter
Sleep 3s

# --- 2. five tools, over streamable HTTP --------------------------------
Type `source demo/mcp.sh   # wraps curl + bearer token + SSE unwrapping`
Enter
Sleep 1500ms
Type `mcp tools/list | jq -r '.result.tools[].name'`
Enter
Sleep 4s

# --- 3. real data -------------------------------------------------------
Type `mcp search_tenders '{"keywords":"software","limit":2}' | jq '.rows[0]'`
Enter
Sleep 5s

# --- 4. every row is dated and traceable to a source file ---------------
Type `# Every result carries its provenance, not just the rows:`
Enter
Type `mcp search_tenders '{"keywords":"software","limit":2}' | jq '{total_matches,withheld,as_of,source_row_count}'`
Enter
Sleep 5s

# --- 5. the payload argues against over-claiming ------------------------
Type `# ~30% of awards publish no dollar figure, so any total is a floor.`
Enter
Type `# The server says so in prose: models repeat sentences, and quietly`
Enter
Type `# ignore fields.`
Enter
Type `mcp summarize_spend '{"group_by":"buyer","limit":3}' | jq -r '.notes[1]'`
Enter
Sleep 6s

# --- 6. the auth boundary is real ---------------------------------------
Type `# This token holds 'read' and nothing else. Exports are refused:`
Enter
Type `mcp export_report '{"tender_refs":["SSC-26-00034447:T"]}' | jq -r '.error.message'`
Enter
Sleep 6s

Type `# github.com/samarpassey/maple-procure`
Enter
Sleep 3s
