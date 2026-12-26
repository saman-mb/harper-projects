"""Bounded, read-only discovery for a link supplied by the private owner."""

import configparser
import http.client
import ipaddress
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from projects import secret

LIMIT = 196608
LINK = re.compile(
    r"""(?ix)(?<![\w@/])(?:https?://|(?:www\.|github\.com/)|(?:[a-z0-9-]+\.)+(?:com|org|net|co|io|dev|app|ai|uk|site|xyz|example)\b)[^\s<>"']*"""
)
GITHUB = re.compile(r"^/([\w-]{1,39})/([\w.-]{1,100})/?$", re.ASCII)


def clean_url(value):
    if len(value) > 1024 or any(c.isspace() or not c.isprintable() for c in value):
        raise ValueError("Invalid address")
    if "://" not in value:
        value = "https://" + value
    url = urlsplit(value)
    host = url.hostname or ""
    if (
        url.scheme != "https"
        or url.netloc.lower() not in (host, host + ":443")
        or url.query
        or "\\" in value
        or not value.isascii()
        or secret(unquote(value))
        or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", host)
        or host.endswith(
            (".local", ".internal", ".localhost", ".home", ".lan", ".onion")
        )
        or any(part in ("..", ".") for part in unquote(url.path).split("/"))
    ):
        raise ValueError(
            "Use a public HTTPS link without credentials or query parameters"
        )
    if host == "www.github.com":
        host = "github.com"
    return "https://" + host + (url.path or "/")


def fetch(url):
    """Pin the vetted address to the socket, while TLS verifies the original hostname."""
    url = clean_url(url)
    for _ in range(3):
        target = urlsplit(url)
        host = target.hostname
        addrs = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(item[4][0]) for item in addrs]
        if not addresses or not all(
            a.is_global and not a.is_multicast and not a.is_reserved for a in addresses
        ):
            raise ValueError("Private destination")
        context = ssl.create_default_context()
        client = http.client.HTTPSConnection(host, 443, timeout=4, context=context)
        try:
            with socket.create_connection((str(addresses[0]), 443), timeout=4) as raw:
                client.sock = context.wrap_socket(raw, server_hostname=host)
                # No cookies, proxy, ambient credentials, or scripts.
                accept = (
                    "application/vnd.github.raw+json"
                    if host == "api.github.com"
                    else "text/html,text/plain,text/markdown"
                )
                client.request(
                    "GET",
                    target.path,
                    headers={
                        "User-Agent": "ProjectIntake/1.0",
                        "Accept": accept,
                        "Accept-Encoding": "identity",
                    },
                )
                with client.getresponse() as r:
                    if r.status in (301, 302, 303, 307, 308):
                        redirect = clean_url(urljoin(url, r.getheader("Location", "")))
                        if urlsplit(redirect).hostname.removeprefix(
                            "www."
                        ) != host.removeprefix("www."):
                            raise ValueError("Use the final URL")
                        url = redirect
                        continue
                    if (
                        r.status != 200
                        or r.getheader("Content-Encoding", "identity") != "identity"
                    ):
                        raise ValueError("Unavailable source")
                    return r.headers.get_content_type(), r.read(LIMIT)
        finally:
            client.close()
    raise ValueError("Too many redirects")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.title = []
        self.parts = []
        self.in_title = False

    skip = {"script", "style", "svg", "template", "noscript", "iframe", "form"}

    def handle_starttag(self, tag, attrs):
        if tag in self.skip:
            self.hidden += 1
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in self.skip:
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if not self.hidden:
            (self.title if self.in_title else self.parts).append(data)


def checkout(dev, owner, repo):
    """A same-name directory alone never identifies the owner's repository."""
    folder = dev / repo
    config = folder / ".git/config"
    if (
        folder.is_symlink()
        or config.parent.is_symlink()
        or config.is_symlink()
        or not config.is_file()
        or config.stat().st_size > 65536
    ):
        return None
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read(config, encoding="utf-8")
        origin = (
            parser.get('remote "origin"', "url", fallback="")
            .lower()
            .rstrip("/")
            .removesuffix(".git")
        )
    except (OSError, UnicodeError, configparser.Error):
        return None
    key = f"{owner}/{repo}".lower()
    if origin in {
        prefix + key
        for prefix in (
            "https://github.com/",
            "git@github.com:",
            "ssh://git@github.com/",
        )
    }:
        return folder


def inspect_source(url, dev):
    url = clean_url(url)
    target = urlsplit(url)
    title = target.hostname
    local = None
    if title == "github.com":
        match = GITHUB.fullmatch(target.path)
        if not match:
            raise ValueError("Use the repository root")
        owner, repo = match[1], match[2].removesuffix(".git")
        if not repo or repo.startswith("."):
            raise ValueError("Missing repository")
        title = owner + "/" + repo
        local = checkout(dev, owner, repo)
        if local:
            readme = next(
                (
                    local / n
                    for n in (
                        "README.md",
                        "Readme.md",
                        "readme.md",
                        "README",
                        "README.rst",
                    )
                    if (local / n).is_file() and not (local / n).is_symlink()
                ),
                None,
            )
            if not readme:
                raise ValueError("No local README")
            with readme.open("rb") as src:
                mime, body = "text/plain", src.read(LIMIT)
        else:
            mime, body = fetch("https://api.github.com/repos/" + title + "/readme")
    else:
        mime, body = fetch(url)
    value = body.decode("utf-8", errors="replace")
    if mime == "text/html":
        page = Page()
        page.feed(value)
        title = " ".join(page.title).strip() or title
        value = " ".join(page.parts)
    elif mime not in (
        "text/plain",
        "text/markdown",
        "application/vnd.github.raw+json",
        "text/x-markdown",
    ):
        raise ValueError("Unsupported content")
    excerpt = " ".join(value.split())[:4800]
    title = " ".join(title.split())[:110]
    if (
        not excerpt
        or secret(excerpt)
        or secret(title)
        or not (title + excerpt).isprintable()
    ):
        raise ValueError("Unusable source")
    return dict(
        url=url, title=title, excerpt=excerpt, checkout=local.name if local else None
    )
