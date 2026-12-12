import pytest

from app.services.domains import InvalidDomain, normalize_website


@pytest.mark.parametrize("raw,domain", [
    ("acme.io", "acme.io"),
    ("https://www.Acme.io/pricing?x=1", "acme.io"),
    ("http://app.acme.io", "acme.io"),
    ("  WWW.ACME.IO.  ", "acme.io"),
    ("acme.co.uk", "acme.co.uk"),
    ("https://shop.acme.co.uk/path", "acme.co.uk"),
    ("münchen.de", "xn--mnchen-3ya.de"),
])
def test_valid(raw, domain):
    nd = normalize_website(raw)
    assert nd.domain == domain
    assert nd.website_url == f"https://{domain}"


@pytest.mark.parametrize("raw,reason", [
    ("", "Empty"),
    ("not a url", "whitespace"),
    ("ftp://acme.io", "scheme"),
    ("http://127.0.0.1", "IP"),
    ("localhost", "public hostname"),
    ("acme", "public hostname"),
    ("acme.notarealtld", "Public Suffix"),
    ("co.uk", "public suffix"),
    ("https://linkedin.com/company/acme", "LinkedIn"),
    ("jane@acme.io", "email"),
    ("acme_corp.io", "invalid characters"),
])
def test_invalid(raw, reason):
    with pytest.raises(InvalidDomain) as exc:
        normalize_website(raw)
    assert reason.lower() in str(exc.value).lower()
