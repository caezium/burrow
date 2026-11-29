# Landing-page stargazer logos

The landing page's “Starred on GitHub by people at” strip uses public GitHub
company fields initially checked on 2026-11-12 against all 1,747 stargazers of
[`caezium/burrow`](https://github.com/caezium/burrow/stargazers).
Samsung was added after checking new stargazers on 2026-11-30 (Hong Kong time).
Affiliations are self-reported at the time of the check; they are not evidence
of product usage or corporate endorsement.

Parent and subsidiary brands are intentionally displayed separately. Microsoft
is included through LinkedIn, Salesforce through Heroku, and Okta through Auth0.
The strip displays brands, not a count of unique employers or people.

| Displayed brand | Public profile evidence |
| --- | --- |
| ByteDance | [ayamir](https://github.com/ayamir), [kiritoxkiriko](https://github.com/kiritoxkiriko) |
| Samsung | [rogerkibbe](https://github.com/rogerkibbe) lists Samsung and describes his generative and conversational AI work there; starred on 2026-11-28 |
| Microsoft, LinkedIn | [squizzeak](https://github.com/squizzeak) lists LinkedIn |
| Cloudflare | [punkeel](https://github.com/punkeel) |
| IBM | [cage1016](https://github.com/cage1016) |
| Cisco, Splunk | [colinkuo](https://github.com/colinkuo) lists both |
| Salesforce, Heroku | [elzoona](https://github.com/elzoona) lists Heroku |
| Okta, Auth0 | [Widcket](https://github.com/Widcket) lists Auth0 |
| Alibaba | [looksgood](https://github.com/looksgood), [TingGe](https://github.com/TingGe), [SwimmingLiu](https://github.com/SwimmingLiu), [liujiayi771](https://github.com/liujiayi771) |
| Tencent | [ghostzhang](https://github.com/ghostzhang), [Nat30](https://github.com/Nat30), [liujianpc](https://github.com/liujianpc) |

Ownership references:

- [LinkedIn and Microsoft](https://www.linkedin.com/help/linkedin/answer/a8314159)
- [Splunk and Cisco](https://www.splunk.com/en_us/blog/leadership/cisco-completes-acquisition-of-splunk.html)
- [Auth0 and Okta](https://auth0.com/blog/okta-acquisition-announcement/)
- [Heroku and Salesforce](https://www.heroku.com/about/)

## Assets

All SVGs are served locally. Thirteen marks come from
[Simple Icons 11.15.0](https://github.com/simple-icons/simple-icons/tree/11.15.0/icons),
distributed under [CC0](https://github.com/simple-icons/simple-icons/blob/11.15.0/LICENSE.md).
Filenames match the upstream icon slugs except `alibaba.svg`, which uses the
shared Alibaba symbol from `alibabadotcom.svg`.

The Tencent wordmark comes from the
[2022 vector revision on Wikimedia Commons](https://upload.wikimedia.org/wikipedia/commons/archive/2/22/20230918212457%21Tencent_Logo.svg),
listed as a public-domain text logo on its
[source page](https://commons.wikimedia.org/wiki/File:Tencent_Logo.svg).
Company names and marks remain the property of their respective owners.

Keep the single source list in `docs/index.html` in sync with this evidence.
JavaScript duplicates it only for the visual loop; the duplicate is inert and
hidden from assistive technology. Without JavaScript or with reduced motion,
the original list wraps and every brand remains visible.

Click or tap anywhere on the logo strip to pause or resume it. A transparent
native button covers the strip, keeping the same control available through Tab
and Enter/Space with a keyboard focus outline and localized accessible labels.
Hovering alone does not pause it, so clicking again resumes immediately.

After editing the source list, run `python3 scripts/site-i18n.py --extract` and
`python3 scripts/site-i18n.py` to update the catalogs and generated language pages.
