import json, sys, os, html
root = sys.argv[1]
p = os.path.join(root, "project")
deck = json.load(open(os.path.join(p, "deck.json")))
blobs = {"/_blob/1aaf5891a44ae0791a9d88bbb775e57a": "images/maxcut-demo.webp"}
fonts = "".join(f'<link rel="stylesheet" href="{html.escape(f["href"])}">\n' for f in deck["faces"].values() if "href" in f)
secs = []
for sid in deck["order"]:
    s = open(os.path.join(p, "slides", sid + ".html")).read()
    for k, v in blobs.items(): s = s.replace(k, v)
    secs.append(s)
out = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(deck["title"])}</title>
{fonts}<link rel="stylesheet" href="project/deck.css">
<style>
/* Preview only: stacks the 1920x1080 slides and scales them to the window. Notes (<aside>) are hidden. */
html,body{{margin:0;background:#e0e0e0}}
body{{counter-reset:page;padding:24px 0}}
section{{position:relative;width:1920px;height:1080px;box-sizing:border-box;overflow:hidden;
  margin:0 auto 24px;zoom:var(--z,0.5);box-shadow:0 2px 8px rgba(0,0,0,.2)}}
section aside{{display:none}}
</style>
<script>
function fit(){{document.documentElement.style.setProperty('--z',Math.min(1,(innerWidth-48)/1920));}}
addEventListener('resize',fit);fit();
</script>
</head>
<body>
<!-- Generated from project/ by build_preview.py; edit project/ and rebuild, not this file. -->
{chr(10).join(secs)}
</body></html>
"""
open(os.path.join(root, "preview.html"), "w").write(out)

# A copy with the styles and pictures inside it, to open or send as one file.
import base64
one = out.replace('<link rel="stylesheet" href="project/deck.css">',
                  '<style>\n' + open(os.path.join(p, "deck.css")).read() + '\n</style>')
for path in blobs.values():
    data = base64.b64encode(open(os.path.join(root, path), "rb").read()).decode()
    one = one.replace(f'src="{path}"', f'src="data:image/webp;base64,{data}"')
open(os.path.join(root, "concepts-over-syntax.html"), "w").write(one)
