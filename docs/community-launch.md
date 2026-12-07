# Community launch checklist

The release maintainer owns these checks for the first public release under
the `open-data-marketplace` GitHub organization. Record the results in the
release checklist with the repository URL, date and account responsible.

1. Verify that Piethein Strengholt can access advisories and moderation reports
   and receives repository security notifications. Record in the release
   checklist that Piethein is the sole contact at launch and that reports may
   wait during his absence. [GitHub security notification settings](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository#configuring-notifications-for-private-vulnerability-reporting)
2. From an outside account, send a harmless test message to the contact listed
   in the [security policy](../SECURITY.md). Confirm Piethein can receive and
   acknowledge it. Record the date, sender and acknowledgement privately.
3. Enable **Private vulnerability reporting** in the release repository's
   **Settings → Advanced Security** as part of the public visibility cutover.
   From an ordinary signed-in account outside the organization, verify the
   form is private and submit a clearly labelled test with synthetic details.
   Confirm Piethein receives it and can respond. Close the test report
   privately after verification. [GitHub private reporting setup](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository)
4. Enable **Reported content** in the release repository's moderation settings
   and choose the broadest reporting access available. Verify the moderation
   queue and the GitHub abuse reporting link in the Code of Conduct.
   Enable organization Discussions with the
   release repository as its source. Use it for questions, ideas and
   announcements. From the issue chooser, open the bug template and check that
   contributors can find the private reporting instructions and Discussions.
   [GitHub moderation settings](https://docs.github.com/en/communities/moderating-comments-and-conversations/managing-how-contributors-report-abuse-in-your-organizations-repository) · [Organization Discussions setup](https://docs.github.com/en/enterprise-cloud@latest/organizations/managing-organization-settings/enabling-or-disabling-github-discussions-for-an-organization)
5. Confirm the latest stable public tag is listed on Releases and agrees with
   the policy. Before announcing the project, record successful outside-account
   checks for the private form, the contact address, moderation routing and
   Piethein's access.
   [Security policy](../SECURITY.md) · [Code of Conduct](../CODE_OF_CONDUCT.md)

## Verify the default branch

After the destination has an Actions run, require pull requests into `main` and
select **Required application checks** from GitHub Actions as a required status
check. Verify from a contributor account that a pull request with a pending or
failed check cannot merge. Record the result in the private handover. Use the
manual **Backend release receipt** for the exact release commit.
[GitHub protected branch settings](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging)

## Prepare the public repository

- Describe the repository as an open platform for discovering governed data
  products, publishing contracts and reviewing access requests. Suggested
  topics include `data-governance`, `data-catalog`, `data-products`, `metadata`
  and `open-data-contract-standard`.
- Record permission to publish the final file selection and retain required
  attribution. Give the release maintainer the export manifest, approved
  exceptions and redacted scan results. Have a second reviewer check the
  selection before changing visibility. [Source export checks](release-supply-chain.md#first-public-release)
- Confirm that dependency updates produce reviewable pull requests, that
  workflow action SHAs remain pinned and that lockfile updates pass CI.
  Keep the standalone demo lock under a separate manual review.
- Publish release notes with the tested version, installation requirements,
  compatibility limitations and links to the support and security policies.
  Record the hosted quality, concurrency and deployment results for that release.
