"""Build-time only: fetch public-domain evaluation portraits from Wikimedia Commons.

Usage: python3 tools/fetch_benchmark.py

Downloads a development set and a disjoint held-out set (NASA official
portraits, U.S. government works), keeps only files whose Commons metadata
license is "Public domain", and writes benchmarks/<split>/manifest.json with
URL, license, author/credit and SHA-256. The application never downloads
anything at runtime; this tool exists only to assemble evaluation data.
"""
import hashlib
import json
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "crowd-art-eval/0.1 (offline renderer evaluation; build-time fetch)"}

SPLITS = {
    "development": [
        "File:Mae Jemison - Official portrait of 1987 astronaut candidate.jpg",
        "File:Jonny Kim official portrait.jpg",
        "File:Jasmin Moghbeli official portrait.jpg",
        "File:Frank Rubio official portrait.jpg",
        "File:Kalpana Chawla, NASA photo portrait in orange suit.jpg",
        "File:Official portrait of astronaut Linda M. Godwin.jpg",
        "File:Official Portrait - Astronaut Michael A. Baker.jpg",
        "File:NASA astronaut Leland D. Melvin with his dogs Jake and Scout.jpg",
    ],
    "heldout": [
        "File:Nicole Mann portrait with Boeing flight suit.jpg",
        "File:Ilan Ramon, NASA photo portrait in orange suit.jpg",
        "File:Laurel Clark, NASA photo portrait in blue suit.jpg",
        "File:Kenneth Cockrell - Official portrait of astronaut candidate.jpg",
        "File:Official portrait of astronaut Pamela A. Melroy.jpg",
        "File:Jessica Meir official portrait in an EMU (B&W).jpg",
        "File:Curtis L. Brown - Official portrait of 1987 astronaut candidate.jpg",
        "File:Official portrait of Astronaut Jerry M. Linenger.jpg",
    ],
}


def get(url):
    # curl uses the system certificate store (python.org builds may lack CA certs)
    import subprocess
    for attempt in range(5):
        r = subprocess.run(["curl", "-sfL", "-m", "60", "-A", UA["User-Agent"], url], capture_output=True)
        if r.returncode == 0:
            return r.stdout
        time.sleep(2 + 3 * attempt)
    raise RuntimeError(f"fetch failed: {url}")


def main():
    for split, titles in SPLITS.items():
        d = ROOT / "benchmarks" / split
        d.mkdir(parents=True, exist_ok=True)
        man = []
        for i, t in enumerate(titles):
            q = urllib.parse.urlencode(dict(action="query", titles=t, prop="imageinfo", iiprop="url|extmetadata|size",
                                            iiurlwidth=1400, format="json"))
            info = json.loads(get("https://commons.wikimedia.org/w/api.php?" + q))
            page = next(iter(info["query"]["pages"].values()))
            if "imageinfo" not in page:
                print("missing", t)
                continue
            ii = page["imageinfo"][0]
            em = ii.get("extmetadata", {})
            lic = em.get("LicenseShortName", {}).get("value", "")
            if "public domain" not in lic.lower():
                print("skip (license)", t, lic)
                continue
            data = get(ii.get("thumburl") or ii["url"])
            name = f"{split[:3]}_{i:02d}.jpg"
            (d / name).write_bytes(data)
            man.append(dict(file=name, title=t, url=ii.get("thumburl") or ii["url"], descriptionurl=ii.get("descriptionurl"),
                            license=lic, credit=em.get("Credit", {}).get("value", "")[:200],
                            artist=em.get("Artist", {}).get("value", "")[:200],
                            sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
            print(split, name, lic, t)
            time.sleep(0.5)
        (d / "manifest.json").write_text(json.dumps(dict(
            split=split, purpose="evaluation only; never used to fit the frozen preset" if split == "heldout"
            else "development: may influence general fixes (then it is no longer unbiased)", items=man), indent=1))


if __name__ == "__main__":
    main()
