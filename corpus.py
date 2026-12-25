#!/usr/bin/env python3
"""Maintain the frozen Typst test inputs. Checking a checkout never uses the network."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache" / "downloads"
UNIVERSE = "https://packages.typst.org/preview"

# These two archives contain artwork excluded from the template licenses.
# Keep the paths and dimensions used by the cover pages, including PNG vs SVG.
COVER_REPLACEMENTS = {
    "classic-uni-thesis": ("0.1.0", "logo/universidad_nacional_de_ingenieria_logo_vector.png"),
    "classic-unipi-thesis": ("0.1.0", "src/cherubino.svg"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url, sha=None, offline=False):
    if sha is not None:
        require(re.fullmatch("[0-9a-f]{64}", sha), f"Invalid checksum for {url}")
        cached = CACHE / sha
        if cached.exists():
            require(digest(cached) == sha, f"Corrupt cache: remove {cached}")
            return cached
    require(not offline, f"Missing cached input: {url}")
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        path = Path(tmp) / "download"
        subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", path, url], check=True)
        actual = digest(path)
        require(sha is None or actual == sha, f"Checksum mismatch: {url}")
        cached = CACHE / actual
        path.replace(cached)
        return cached


def package_url(spec):
    require(re.fullmatch(r"[a-z0-9-]+:\d+\.\d+\.\d+", spec), f"Invalid spec: {spec}")
    return f"{UNIVERSE}/{spec.replace(':', '-')}.tar.gz"


def resample(previous):
    index = json.loads(download(f"{UNIVERSE}/index.json").read_bytes())
    latest = {}
    for item in index:
        if item.get("template"):
            name = item["name"]
            version = tuple(map(int, item["version"].split(".")))
            latest[name] = max(version, latest.get(name, ()))
    specs = [name + ":" + ".".join(map(str, latest[name])) for name in sorted(latest)[::12]]

    def pin(spec):
        return download(package_url(spec), previous.get(spec)).name

    with ThreadPoolExecutor(6) as pool:
        return dict(zip(specs, pool.map(pin, specs)))


def relative(name):
    path = Path(name)
    require(path.parts and not path.is_absolute() and ".." not in path.parts
            and ".git" not in path.parts and "\\" not in name, f"Unsafe path: {name}")
    return path


def unpack(archive, dest, prefix="."):
    """Only copy regular files below the requested directory, never tar links."""
    for item in archive:
        if not item.isfile():
            continue
        path = relative(item.name)
        if path.is_relative_to(prefix):
            output = dest / path.relative_to(prefix)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as f:
                shutil.copyfileobj(archive.extractfile(item), f)


def metadata(root):
    return tomllib.loads((root / "typst.toml").read_text(encoding="utf-8-sig"))


def cover_replacements(packages, spec):
    name, version = spec.split(":")
    if name in COVER_REPLACEMENTS:
        reviewed, path = COVER_REPLACEMENTS[name]
        require(version == reviewed, f"Review cover artwork before updating {spec}")
        target = packages / name / version / path
        require(target.is_file(), f"Missing cover asset: {target}")
        yield ROOT / "replacements" / ("book" + target.suffix), target


def font_sources(starters):
    typesetter = starters["typesetter"]
    google = starters["googleFonts"]
    deb = starters["liberation"]
    inputs = {
        "typesetter": (f"https://codeberg.org/haydn/typesetter/archive/{typesetter['revision']}.tar.gz",
                       typesetter["sha256"]),
        "liberation": ("https://deb.debian.org/debian/pool/main/f/fonts-liberation2/"
                       f"fonts-liberation2_{deb['version']}_all.deb", deb["sha256"]),
    }
    for font in google["files"]:
        url = f"https://raw.githubusercontent.com/google/fonts/{google['revision']}/ofl/{font['path']}"
        inputs[font["family"]] = url, font["sha256"]
        inputs[font["family"] + "/OFL"] = url.rsplit("/", 1)[0] + "/OFL.txt", font["licenseSha256"]
    return inputs


def sources(samples, starters):
    inputs = font_sources(starters)
    packages = dict(starters["dependencies"])
    bundled = []
    for item in starters["templates"]:
        spec = f"{item['name']}:{item['version']}"
        package_url(spec)
        if item.get("source") == "typesetter":
            require(spec not in packages, f"Two sources for {spec}")
            bundled.append(spec)
        else:
            require("source" not in item, f"Unknown source for {spec}")
            require(packages.setdefault(spec, item["sha256"]) == item["sha256"],
                    f"Conflicting pins for {spec}")
    for spec, sha in [*samples.items(), *packages.items()]:
        require(spec not in inputs or inputs[spec][1] == sha, f"Conflicting pins for {spec}")
        inputs[spec] = package_url(spec), sha
    for url, sha in inputs.values():
        require(sha and re.fullmatch("[0-9a-f]{64}", sha), f"Invalid checksum for {url}")
    return inputs, packages, bundled


def fetch_all(inputs, offline):
    def get(pair):
        return download(*pair, offline=offline)

    with ThreadPoolExecutor(6) as pool:
        return dict(zip(inputs, pool.map(get, inputs.values())))


def build(data, samples, starters, offline):
    inputs, packages, bundled = sources(samples, starters)
    files = fetch_all(inputs, offline)

    for spec in samples:
        name, version = spec.split(":")
        dest = data / "templates" / name
        # Model tests parse source only. Keep notices separate from the editable files.
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            root = Path(tmp)
            with tarfile.open(files[spec]) as archive:
                unpack(archive, root)
            template = metadata(root)["template"]
            scaffold = root / relative(template["path"])
            for path in scaffold.rglob("*.typ"):
                target = dest / path.relative_to(scaffold)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            notices = data / "notices" / name
            notices.mkdir(parents=True)
            for path in root.iterdir():
                if path.is_file() and re.match(r"typst\.toml|readme|licen[cs]e|unlicense|copying|notice", path.name, re.I):
                    shutil.copyfile(path, notices / path.name)
        (dest / ".package").write_bytes(f"{name}@{version}\n".encode())
        (dest / ".entrypoint").write_bytes((template["entrypoint"] + "\n").encode())

    for spec in packages:
        with tarfile.open(files[spec]) as archive:
            unpack(archive, data / "packages" / spec.replace(":", "/"))

    with tarfile.open(files["typesetter"]) as archive:
        for spec in bundled:
            path = spec.replace(":", "/")
            unpack(archive, data / "packages" / path, f"typesetter/data/templates/preview/{path}")
    for spec in [*packages, *bundled]:
        for illustration, target in cover_replacements(data / "packages", spec):
            shutil.copyfile(illustration, target)
    extract_fonts(data / "fonts", starters, files)


def extract_fonts(fonts, starters, files):
    with tarfile.open(files["typesetter"]) as archive:
        for family in starters["typesetter"]["fonts"]:
            unpack(archive, fonts / relative(family), f"typesetter/data/fonts/{family}")

    raw = subprocess.check_output(["ar", "p", files["liberation"], "data.tar.xz"])
    dest = fonts / "Liberation Serif"
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for item in archive:
            if item.isfile() and (item.name.endswith("/fonts-liberation2/copyright")
                                  or Path(item.name).match("LiberationSerif-*.ttf")):
                dest.mkdir(parents=True, exist_ok=True)
                (dest / Path(item.name).name).write_bytes(archive.extractfile(item).read())
    for font in starters["googleFonts"]["files"]:
        family = font["family"]
        dest = fonts / relative(family)
        dest.mkdir()
        shutil.copyfile(files[family], dest / "regular.ttf")
        if family + "/OFL" in files:
            shutil.copyfile(files[family + "/OFL"], dest / "OFL.txt")


def is_font(name):
    return name.startswith("data/fonts/") and name.endswith(".ttf")


def install_fonts(starters, expected, actual, offline):
    pins = {k: v for k, v in expected.items() if is_font(k)}
    if pins.keys() <= actual.keys():
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    inputs = {k: v for k, v in font_sources(starters).items() if not k.endswith("/OFL")}
    files = fetch_all(inputs, offline)
    with tempfile.TemporaryDirectory(dir=CACHE.parent) as tmp:
        stage = Path(tmp)
        extract_fonts(stage / "data/fonts", starters, files)
        downloaded = {f.relative_to(stage).as_posix(): digest(f) for f in stage.rglob("*.ttf")}
        require(downloaded == pins, "Downloaded fonts differ from checksums.json")
        for name in pins:
            (stage / name).replace(ROOT / name)


def validate(data, samples, starters, expected):
    cases = starters["templates"]
    require(samples and cases, "Empty corpus")
    require(len({t["name"] for t in cases}) == len(cases), "Duplicate starter")
    require(len({spec.split(":")[0] for spec in samples}) == len(samples), "Duplicate sample")
    deps = {d for t in cases for d in t.get("dependencies", [])}
    require(deps == starters["dependencies"].keys(), "Unused or unpinned dependencies")
    for spec in samples:
        name, version = spec.split(":")
        root = data / "templates" / name
        info = metadata(data / "notices" / name)
        entry = (root / ".entrypoint").read_text().strip()
        require((root / ".package").read_text().strip() == f"{name}@{version}"
                and info["package"]["name"] == name and info["package"]["version"] == version
                and entry == info["template"]["entrypoint"] and (root / relative(entry)).is_file(),
                f"Invalid sample: {spec}")
    packages = data / "packages"
    for spec in deps | {f"{t['name']}:{t['version']}" for t in cases}:
        for illustration, target in cover_replacements(packages, spec):
            require(digest(target) == digest(illustration), f"Unexpected cover artwork: {spec}")
        root = packages / spec.replace(":", "/")
        package = metadata(root)["package"]
        require(f"{package['name']}:{package['version']}" == spec, f"Wrong package: {spec}")
        require((root / relative(package["entrypoint"])).is_file(), f"Missing library: {spec}")
    for case in cases:
        root = packages / case["name"] / case["version"]
        entry = root / relative(case.get("path", "template")) / relative(case.get("entrypoint", "main.typ"))
        require(entry.is_file(), f"Missing entrypoint: {entry}")
        for family in case.get("fonts", []):
            folder = data / "fonts" / relative(family)
            require(any(is_font(k) and k.startswith(f"data/fonts/{family}/") for k in expected),
                    f"Missing font pin: {family}")
            require(any(f.name.startswith(("LICENSE", "OFL", "copyright")) for f in folder.iterdir()),
                    f"Missing font notice: {family}")


def checksums(root):
    result = {}
    require(not (root / "data").is_symlink(), "Unexpected link: data")
    for path in [root / "samples.json", root / "starters.json", *sorted((root / "data").rglob("*"))]:
        require(not path.is_symlink(), f"Unexpected link: {path}")
        if not path.is_dir():
            result[path.relative_to(root).as_posix()] = digest(path)
    return result


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "fonts", "sync", "resample"])
    parser.add_argument("--offline", action="store_true", default=os.environ.get("OFFLINE") == "1",
                        help="use only local files and cached downloads")
    args = parser.parse_args()
    starters = json.loads((ROOT / "starters.json").read_bytes())
    samples = json.loads((ROOT / "samples.json").read_bytes())
    if args.command in ("check", "fonts"):
        sources(samples, starters)
        expected = json.loads((ROOT / "checksums.json").read_bytes())
        actual = checksums(ROOT)
        for name in sorted(expected.keys() | actual.keys()):
            if is_font(name) and name not in actual:
                continue
            require(expected.get(name) == actual.get(name), f"Missing, extra or changed file: {name}")
        validate(ROOT / "data", samples, starters, expected)
        if args.command == "fonts":
            install_fonts(starters, expected, actual, args.offline)
    else:
        CACHE.mkdir(parents=True, exist_ok=True)
        if args.command == "resample":
            require(not args.offline, "Resampling needs the live index")
            samples = resample(samples)
        with tempfile.TemporaryDirectory(dir=CACHE.parent) as tmp:
            stage = Path(tmp)
            build(stage / "data", samples, starters, args.offline)
            write_json(stage / "samples.json", samples)
            shutil.copyfile(ROOT / "starters.json", stage / "starters.json")
            expected = checksums(stage)
            validate(stage / "data", samples, starters, expected)
            write_json(stage / "checksums.json", expected)
            # Keep the previous snapshot until every replacement has succeeded.
            replaced = []
            try:
                for name in ["data", "samples.json", "checksums.json"]:
                    if (ROOT / name).exists():
                        (ROOT / name).rename(stage / ("old-" + name))
                    replaced.append(name)
                    (stage / name).rename(ROOT / name)
            except BaseException:
                for name in reversed(replaced):
                    if (ROOT / name).exists():
                        (ROOT / name).rename(stage / name)
                    if (stage / ("old-" + name)).exists():
                        (stage / ("old-" + name)).rename(ROOT / name)
                raise
    print(f"OK: {len(samples)} samples, {len(starters['templates'])} starters, "
          f"{len(starters['dependencies'])} dependencies")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"corpus: {error}")
