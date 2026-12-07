import type { ComparedRelease } from './compared_release'
import type { ReleaseChange } from './release_change'
import type { DeclarationIssue } from './declaration_issue'
import type { AffectedMajor } from './affected_major'

export interface CompatibilityReport {
  policy_version?: "marketplace-release-compatibility-v1"
  compared_release: ComparedRelease | null
  requested_release: string
  changes?: ReleaseChange[]
  minimum_version_category: "initial" | "patch" | "minor" | "major" | "unproven"
  interface_compatibility: "initial" | "catalog_proven" | "breaking" | "unproven"
  permitted: boolean
  blockers?: DeclarationIssue[]
  warnings?: DeclarationIssue[]
  affected_sibling_majors?: AffectedMajor[]
  physical_runtime_compatibility?: "not_established"
}
