import ipaddress
import re
import socket
from urllib.parse import urlsplit

import requests
from playwright.sync_api import sync_playwright


def domain(raw):
    name = raw.strip().lower().removeprefix("https://").rstrip("/").removeprefix("www.")
    if len(name) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", name
    ):
        raise ValueError("Enter a public domain")
    return name


def public_ip(host):
    ip = ipaddress.ip_address(socket.gethostbyname(host))
    if not ip.is_global or ip.is_multicast:
        raise ValueError("Private destination")
    return str(ip)


def homepage(host):
    # Pin both allowed names before Chromium starts. Deny every other host.
    rules = [f"MAP {host} {public_ip(host)}"]
    try:
        rules.append(f"MAP www.{host} {public_ip('www.' + host)}")
    except socket.gaierror:
        pass
    allowed = {host, "www." + host}
    if host == "gitlab.com":
        rules.append(f"MAP about.gitlab.com {public_ip('about.gitlab.com')}")
        allowed.add("about.gitlab.com")
    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path="/usr/bin/chromium",
            args=[
                "--no-proxy-server",
                "--disable-quic",
                "--host-resolver-rules=" + ", ".join(rules + ["MAP * ~NOTFOUND"]),
            ],
        )
        try:
            page = b.new_page(
                java_script_enabled=False,
                service_workers="block",
                accept_downloads=False,
            )

            def guard(route):
                u = urlsplit(route.request.url)
                if (
                    route.request.resource_type == "document"
                    and u.scheme == "https"
                    and u.netloc in allowed
                ):
                    route.continue_()
                else:
                    route.abort()

            page.route("**/*", guard)
            r = page.goto("https://" + host, wait_until="commit", timeout=30000)
            if not r or not r.ok:
                raise ValueError("Blocked")
            # Read above-the-fold content without waiting on slow asset requests.
            page.locator("body").wait_for(state="attached", timeout=12000)
            page.wait_for_function(
                "document.body && (document.body.innerText.length > 300 || document.readyState !== 'loading')",
                timeout=12000,
            )
            body = " ".join(page.locator("body").inner_text(timeout=10000).split())[
                :1600
            ]
            if len(body) < 50 or re.search(
                "verify you are human|captcha|just a moment", body, re.IGNORECASE
            ):
                raise ValueError("Unavailable")
            meta = page.locator('meta[name="description"]').first
            summary = meta.get_attribute("content") if meta.count() else ""
            text = " ".join(f"{page.title()} {summary or ''} {body}".split())
            return {"url": page.url, "text": text[:2000]}
        finally:
            b.close()


def related(url, host):
    name = urlsplit(url or "").hostname or ""
    return name == host or name.endswith("." + host)


def search(host, source):
    if source == "github":
        org = host.split(".")[0]
        r = requests.get("https://api.github.com/orgs/" + org, timeout=8)
        r.raise_for_status()
        info = r.json()
        website = info.get("blog") or ""
        if not related(
            website if "://" in website else "https://" + website, host
        ) or not info.get("is_verified"):
            raise LookupError()
        text = f"{info['login']} — {info.get('description') or ''} ({info['public_repos']} public repositories)"
        return {"url": "https://github.com/" + org, "text": text[:500]}
    if source == "hn":
        url = f"https://hn.algolia.com/api/v1/search?query={host}&restrictSearchableAttributes=url&tags=story"
        items = requests.get(url, timeout=8).json()["hits"]
        matches = [
            f"{i['title']} ({i['points']} points, item {i['objectID']})"
            for i in items
            if related(i.get("url"), host)
        ]
    else:
        url = f"https://registry.npmjs.org/-/v1/search?text={host}&size=20"
        items = requests.get(url, timeout=8).json()["objects"]
        matches = [
            i["package"]["name"] + " " + (i["package"].get("description") or "")[:110]
            for i in items
            if related(i["package"]["links"].get("homepage"), host)
        ]
    if not matches:
        raise LookupError()
    return {"url": url, "text": " | ".join(matches[:3])[:500]}


def collect(host):
    data = {}
    for key in ("site", "hn", "npm", "github"):
        try:
            data[key] = homepage(host) if key == "site" else search(host, key)
        except Exception as e:
            print(host, key, type(e).__name__, flush=True)
    return data
