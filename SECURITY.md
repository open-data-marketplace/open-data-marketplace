# Security policy

## Supported versions

Security fixes target the latest stable tagged Open Data Marketplace release.
At launch, this means the first stable public release. Older tags, prereleases
and development snapshots do not receive separate security patches. Upgrade to
the latest stable release before seeking a fix. Reports affecting a development
snapshot are welcome if they could affect a future release.
See the repository's **Releases** page for published versions.

## Report a vulnerability privately

Email **Piethein Strengholt**, the project's security contact, with a
brief summary and the affected release or commit. Ask him to arrange a secure
channel if the report includes sensitive evidence. [Email Piethein](mailto:piethein@strengholt-online.nl?subject=ODM%20security%20report)

When GitHub private reporting is enabled, you can also use **Report a
vulnerability** under the repository's **Security → Advisories** page. Piethein
monitors both channels. Acknowledgment may take longer during his absence. Keep
vulnerability details, credentials and personal data out of public issues,
discussions and pull requests.

Include the affected release or commit, component, relevant configuration and
permissions, likely impact, and concise reproduction details using synthetic
data and systems you are authorized to test.

## How reports are handled

Piethein acknowledges reports privately, confirms affected versions, and
coordinates mitigation and a fix. For a confirmed issue, he agrees on
publication timing and credit with the reporter, then publishes an advisory
with affected and fixed versions, mitigations and upgrade instructions.
He may request a CVE through GitHub when appropriate.
