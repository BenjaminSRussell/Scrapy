"""Generate Rust parity fixtures from the Python reference implementation.

Usage: python3 -I gen.py <path-to-url_canon.py>
Prints TSV rows: input<TAB>canonical-or-NONE<TAB>url_hash
Inputs must not contain tabs or newlines.
"""
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("url_canon", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

INPUTS = [
    "https://UConn.EDU/Admissions/",
    "https://uconn.edu/admissions",
    "https://uconn.edu:443/admissions/",
    "https://uconn.edu/admissions?utm_source=email&utm_medium=x",
    "https://uconn.edu/admissions/?fbclid=abc#apply",
    "HTTPS://uconn.edu/admissions?utm_custom_thing=1",
    "http://Example.edu:80/a/b/",
    "https://example.edu/",
    "https://example.edu",
    "https://x.edu/p?b=2&a=1&utm_campaign=z",
    "https://x.edu/s?reference=7&sources=all",
    "mailto:a@b.edu",
    "javascript:void(0)",
    "/relative/path",
    "",
    "ftp://x.edu/f",
    "https://x.edu/a?flag&b=",
    "https://x.edu/a?z=1&z=0&a=%20x+y",
    "https://x.edu/a?q=caf%C3%A9&Q=1",
    "https://x.edu/a?k=%ZZ&j=2",
    "https://x.edu/%7Euser/%2fdoc",
    "https://x.edu/%C0%AF../etc",
    "https://x.edu/café/Maïson",
    "https://x.edu/a b/c",
    "https://München.de/x",
    "https://bücher.de/",
    "https://xn--bcher-kva.de/",
    "https://news.bbc.co.uk/Path/",
    "https://user:Pass@Host.EDU:8080/x",
    "http://[::1]:80/x",
    "https://[2001:DB8::1]:8443/y/",
    "https://host.edu:abc/z",
    "https://host.edu./trail",
    "https://x.edu/a;b",
    "https://x.edu/;p/a",
    "https://x.edu/p#frag",
    "https://x.edu?",
    "https://x.edu/a?=novalue",
    "https://x.edu/Fiﬁle",
    "https://x.edu/Page/",
]

for raw in INPUTS:
    canon = mod.canonicalize_url(raw)
    h = mod.url_hash(raw)
    print(f"{raw}\t{canon if canon is not None else 'NONE'}\t{h}")
