import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

async function openEdit(page) {
  // Management keeps its existing route when chosen from the Asset Actions menu.
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByRole('menuitem', { name: 'Edit asset' }).click()
}

for (const width of [1536, 1024, 768, 390])
  for (const theme of ['light', 'dark'])
    test(`${width} ${theme}: administrator or custodian can maintain an authorized asset`, async ({
      page,
    }) => {
      // Server capabilities represent direct or inherited custody without granting platform administration.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const currentUser = {
        id: 1,
        username: 'marketplace.admin',
        firstname: 'Morgan',
        lastname: 'Admin',
        email: 'admin@example.test',
        domain_id: null,
        role: width === 1536 ? 'admin' : 'guest',
        roles_and_responsibilities: [],
      }
      const alex = {
        id: 7,
        username: 'alex.owner',
        firstname: 'Alex',
        lastname: 'Owner',
        email: 'alex@example.test',
      }
      const jane = {
        id: 8,
        username: 'jane.doe',
        firstname: 'Jane',
        lastname: 'Doe',
        display_name: 'Jane Doe',
        email: 'jane@example.test',
      }
      const editData = {
        id: 5,
        name: 'active_marker',
        display_name: 'Active marker',
        external_qualified_name: 'warehouse.customer.active_marker',
        asset_type: { id: 4, name: 'Column', code: 'column' },
        source_system: { id: 2, name: 'Customer warehouse' },
        status: 'active',
        description: 'Indicates whether the customer relationship is active.',
        owner: { id: alex.id, display_name: 'Alex Owner', email: alex.email },
        updated_at: '2026-10-19T12:00:00Z',
      }
      let detail = {
        id: 5,
        asset_type_id: 4,
        effective_data_domain_id: 21,
        name: editData.name,
        display_name: editData.display_name,
        description: editData.description,
        status: 'active',
        origin: 'discovered',
        source_system_id: 2,
        external_id: 'column-5',
        external_qualified_name: editData.external_qualified_name,
        external_url: null,
        metadata_json: null,
        created_at: '2026-10-01T00:00:00Z',
        updated_at: '2026-10-19T12:00:00Z',
        first_discovered_at: '2026-10-01T00:00:00Z',
        last_seen_at: '2026-10-19T12:00:00Z',
        metadata_updated_at: null,
        data_owner_id: alex.id,
        data_owner_since: '2026-10-01T12:00:00Z',
        asset_type: { id: 4, code: 'column', name: 'Column', icon: null },
        source_system: {
          id: 2,
          code: 'warehouse',
          name: 'Customer warehouse',
          source_type: 'mysql',
          environment: null,
          is_active: true,
        },
        attributes: { items: [], missing_required_codes: [] },
        relationships: null,
        data_product: null,
        ownership: {
          effective: {
            owner: {
              ...alex,
              owner_since: '2026-10-01T12:00:00Z',
              asset_id: 5,
              asset_name: 'Active marker',
            },
            owner_since: '2026-10-01T12:00:00Z',
            asset_id: 5,
            asset_name: 'Active marker',
          },
          conflicts: [],
        },
      }
      let failSave = false
      let access = true
      const writes = []
      const vocabulary = ['Workforce', 'HR', 'Planning'].map((name, index) => ({
        id: index + 1,
        name,
        slug: name.toLowerCase(),
        is_active: true,
        created_at: '2026-10-19T12:00:00Z',
        updated_at: '2026-10-19T12:00:00Z',
      }))
      let assignedTags = [vocabulary[0]]
      const tagWrites = []
      let failTags = false
      let failTagSearch = false
      const levels = ['Public', 'Internal', 'Confidential', 'Highly Confidential'].map(
        (name, index) => ({
          id: index + 1,
          name,
          code: name.toUpperCase().replaceAll(' ', '_'),
          rank: index + 1,
          description: `${name} confidentiality level`,
        }),
      )
      let direct = null
      const effective = () => ({
        target_type: 'DATA_ASSET',
        target_id: 5,
        direct_classification: direct?.classification ?? null,
        direct_assignment_id: direct?.id ?? null,
        effective_classification: direct?.classification ?? {
          code: 'UNCLASSIFIED',
          name: 'Unclassified',
          rank: 0,
        },
        is_inherited: false,
        inherited_from: [],
      })
      const reports = []
      const termLinkWrites = []
      let failTermLink = true
      let termLinked = false
      const pageErrors = []
      page.on('pageerror', (error) => pageErrors.push(error.message))
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const url = new URL(request.url())
        if (url.pathname === '/api/glossaries' && url.searchParams.has('domain_id')) {
          expect(url.searchParams.get('domain_id')).toBe('21')
          return route.fulfill({ json: [{ id: 11, name: 'Customer Glossary' }] })
        }
        if (url.pathname === '/api/business-terms' && url.searchParams.get('compact') === 'true') {
          expect(url.searchParams.get('glossary_id')).toBe('11')
          const terms = [
            { id: 31, glossary_id: 11, name: 'Active customer', definition_preview: '' },
            { id: 32, glossary_id: 11, name: 'Customer record', definition_preview: '' },
          ]
          const query = url.searchParams.get('q').toLowerCase()
          return route.fulfill({
            json: terms.filter((term) => term.name.toLowerCase().includes(query)),
          })
        }
        if (url.pathname === '/api/authorization/capabilities/batch') {
          expect(url.searchParams.get('resource_type')).toBe('business_term')
          return route.fulfill({
            json: {
              items: url.searchParams.getAll('resource_ids').map((id) => ({
                resource_id: Number(id),
                capabilities: { resource_type: 'business_term', edit: id === '31' },
              })),
            },
          })
        }
        if (url.pathname === '/api/data-assets/5/business-term-links')
          return route.fulfill({
            json: termLinked
              ? [{ business_term_id: 31, name: 'Active customer', can_remove: true }]
              : [],
          })
        if (url.pathname === '/api/business-terms/31/asset-mappings/5') {
          expect(request.method()).toBe('DELETE')
          termLinked = false
          return route.fulfill({ status: 204 })
        }
        if (url.pathname === '/api/business-terms/31/asset-mappings') {
          expect(request.method()).toBe('POST')
          termLinkWrites.push(request.postDataJSON())
          if (failTermLink) return route.fulfill({ status: 503, json: {} })
          termLinked = true
          return route.fulfill({ status: 201, json: { id: 1, business_term_id: 31, asset_id: 5 } })
        }
        if (url.pathname === '/api/classifications/effective/batch')
          return route.fulfill({ json: [effective()] })
        if (url.pathname === '/api/classifications/effective/DATA_ASSET/5')
          return route.fulfill({ json: effective() })
        if (url.pathname === '/api/classifications') return route.fulfill({ json: levels })
        if (url.pathname === '/api/classifications/impact-preview')
          return route.fulfill({
            json: { total: 0, counts_by_type: {}, sample: [], sample_truncated: false },
          })
        if (url.pathname === '/api/classification-assignments') {
          if (request.method() === 'GET')
            return route.fulfill({ json: { items: direct ? [direct] : [], total: direct ? 1 : 0 } })
          direct = {
            ...request.postDataJSON(),
            id: 1,
            classification: levels.find(
              (level) => level.id === request.postDataJSON().classification_id,
            ),
            row_version: 1,
            created_by: 1,
            created_at: editData.updated_at,
            updated_at: editData.updated_at,
          }
          return route.fulfill({ status: 201, json: direct })
        }
        if (url.pathname === '/api/classification-assignments/1') {
          if (request.method() === 'DELETE') {
            expect(request.headers()['if-match']).toBe('"1"')
            direct = null
            return route.fulfill({ status: 204 })
          }
        }
        if (url.pathname === '/api/tags/entities/data_asset/5/permissions')
          return route.fulfill({ json: { can_assign: access, contexts: [] } })
        if (url.pathname === '/api/tags/entities/data_asset/5') {
          if (request.method() === 'PATCH') {
            if (failTags)
              return route.fulfill({ status: 503, json: { detail: 'Tag save unavailable' } })
            const body = request.postDataJSON()
            expect(body.expected_tag_ids).toEqual(assignedTags.map((tag) => tag.id))
            tagWrites.push(body)
            assignedTags = vocabulary.filter((tag) => body.tag_ids.includes(tag.id))
          }
          return route.fulfill({ json: { items: assignedTags, total: assignedTags.length } })
        }
        if (url.pathname === '/api/tags') {
          if (failTagSearch)
            return route.fulfill({ status: 503, json: { detail: 'Tag search unavailable' } })
          const items = vocabulary.filter((tag) =>
            tag.name.toLowerCase().includes((url.searchParams.get('search') ?? '').toLowerCase()),
          )
          return route.fulfill({ json: { items, total: items.length } })
        }
        if (url.pathname === '/api/data-assets/5/logical-link')
          return route.fulfill({
            json: { version: 'a'.repeat(64), model: null, logical: null, logical_count: 0 },
          })
        if (url.pathname === '/api/auth/session') return route.fulfill({ json: currentUser })
        if (url.pathname === '/api/authorization/capabilities/domains')
          return route.fulfill({
            json: {
              resource_type: 'data_issue',
              items: [
                { resource_id: 21, capabilities: { resource_type: 'data_issue', create: true } },
              ],
            },
          })
        if (url.pathname === '/api/authorization/capabilities')
          return route.fulfill({
            json: {
              resource_type: url.searchParams.get('resource_type'),
              edit: url.searchParams.get('resource_type') === 'data_asset' && access,
              create: url.searchParams.get('resource_type') === 'data_issue',
              manage_ownership: access,
            },
          })
        if (url.pathname === '/api/users') return route.fulfill({ json: [currentUser, alex, jane] })
        if (url.pathname === '/api/domains')
          return route.fulfill({
            json: [
              {
                id: 21,
                name: 'Customer',
                description: 'Customer data',
                functional_owner_id: currentUser.id,
                icon: 'users',
              },
            ],
          })
        if (url.pathname === '/api/source-systems/2')
          return route.fulfill({
            json: {
              id: 2,
              name: 'Customer warehouse',
              application_domain_id: null,
              data_domain_id: null,
            },
          })
        if (url.pathname === '/api/data-issues' && request.method() === 'POST') {
          reports.push(request.postDataJSON())
          return route.fulfill({
            status: 201,
            json: { reference: 'DI-ASSET', data_domain: { id: 21, name: 'Customer' } },
          })
        }
        if (url.pathname === '/api/assets/5/relationships')
          return route.fulfill({ json: { items: [], total: 0 } })
        if (url.pathname === '/api/assets/5') return route.fulfill({ json: detail })
        if (url.pathname === '/api/data-assets/5' && request.method() === 'PATCH') {
          if (!access)
            return route.fulfill({ status: 403, json: { detail: 'Custody was revoked' } })
          if (failSave)
            return route.fulfill({ status: 422, json: { detail: 'Invalid data asset update' } })
          const payload = request.postDataJSON()
          writes.push(payload)
          editData.description = payload.description ?? editData.description
          editData.owner =
            payload.data_owner_id === null
              ? null
              : payload.data_owner_id === jane.id
                ? { id: jane.id, display_name: 'Jane Doe', email: jane.email }
                : editData.owner
          detail = {
            ...detail,
            description: editData.description,
            data_owner_id: editData.owner?.id ?? null,
            data_owner_since: editData.owner ? '2026-10-19T12:05:00Z' : null,
            updated_at: '2026-10-19T12:05:00Z',
            ownership: {
              effective: editData.owner
                ? {
                    owner: {
                      ...jane,
                      owner_since: '2026-10-19T12:05:00Z',
                      asset_id: 5,
                      asset_name: 'Active marker',
                    },
                    owner_since: '2026-10-19T12:05:00Z',
                    asset_id: 5,
                    asset_name: 'Active marker',
                  }
                : null,
              conflicts: [],
            },
          }
          return route.fulfill({
            json: {
              id: 5,
              description: editData.description,
              owner: editData.owner,
              updated_at: detail.updated_at,
            },
          })
        }
        if (url.pathname === '/api/data-assets/5/edit')
          return route.fulfill({ json: { ...editData } })
        if (url.pathname === '/api/users/search') {
          const matches = 'jane'.includes(url.searchParams.get('search')?.toLowerCase() ?? '')
            ? [{ id: jane.id, display_name: jane.display_name, email: jane.email }]
            : []
          return route.fulfill({ json: { items: matches, total: matches.length } })
        }
        return route.fulfill({ json: { items: [], total: 0 } })
      })

      await privateAccessMode(page)

      await page.goto('/#assets/5')
      await expect(page.getByRole('heading', { name: 'Active marker' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Actions' })).toBeVisible()
      const screenshots =
        process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-custodian-auth-screenshots'
      await mkdir(screenshots, { recursive: true })
      await page.screenshot({
        path: `${screenshots}/${theme}-${width}-detail.png`,
        fullPage: true,
        animations: 'disabled',
      })

      if (width === 1536 && theme === 'light') {
        // An Asset without a Product or Domain association requires an explicit triage choice.
        await page.getByRole('button', { name: 'Actions' }).click()
        await page.screenshot({
          path: `${screenshots}/asset-actions-1536-light.png`,
          animations: 'disabled',
        })
        await page.getByRole('menuitem', { name: 'Report an issue' }).click()
        const report = page.getByRole('dialog', { name: 'Report an issue' })
        await expect(report).toContainText('Active marker')
        await page.screenshot({
          path: `${screenshots}/asset-report-1536-light.png`,
          animations: 'disabled',
        })
        await report
          .getByRole('textbox', { name: 'What is wrong?' })
          .fill('Asset definition is outdated')
        await report
          .getByRole('textbox', { name: 'Describe the issue' })
          .fill('The current description does not match the available records.')
        await report.getByTestId('submit-product-issue').click()
        await expect(report).toContainText('Choose a responsible Data Domain.')
        await report.getByRole('combobox', { name: 'Responsible Data Domain' }).click()
        await report.getByRole('option', { name: 'Customer' }).click()
        await report.getByTestId('submit-product-issue').click()
        await expect(report).toHaveCount(0)
        expect(reports).toHaveLength(1)
        expect(reports[0]).toMatchObject({
          data_domain_id: 21,
          subjects: [{ subject_type: 'asset', subject_id: 5, role: 'PRIMARY' }],
        })
      }
      if (width === 390 && theme === 'dark') {
        // The compact menu stays within a narrow dark viewport before editing.
        await page.getByRole('button', { name: 'Actions' }).click()
        await page.screenshot({
          path: `${screenshots}/asset-actions-390-dark.png`,
          animations: 'disabled',
        })
        await page.keyboard.press('Escape')
      }

      await openEdit(page)
      await expect(page).toHaveURL(/#assets\/5\/edit$/)
      const definition = page.getByRole('textbox', { name: 'Definition' })
      await expect(definition).toHaveValue(editData.description)
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()
      await expect(page.getByRole('heading', { name: 'Asset information' })).toBeVisible()
      // Compact the page without hiding the two classification levels or the definition counter.
      const information = page.getByRole('region', { name: 'Asset information' })
      const classification = page.getByRole('region', { name: 'Data classification' })
      await expect(definition).toHaveAttribute('rows', '3')
      await expect(classification).toContainText('Administrators save classification separately')
      const informationBox = await information.boundingBox()
      const classificationBox = await classification.boundingBox()
      if (width >= 1024) {
        expect(classificationBox.x).toBeGreaterThan(informationBox.x)
        expect(classificationBox.y).toBeCloseTo(informationBox.y)
      } else {
        expect(classificationBox.y).toBeGreaterThanOrEqual(informationBox.y + informationBox.height)
      }
      await definition.focus()
      await page.screenshot({
        path: `${screenshots}/${theme}-${width}-edit.png`,
        fullPage: true,
        animations: 'disabled',
      })

      // A mapping retry preserves the selected Term and a separate unsaved definition.
      const glossaryPicker = page.getByRole('combobox', { name: 'Glossary', exact: true })
      const termPicker = page.getByRole('combobox', { name: 'Business term', exact: true })
      const linkTerm = page.getByRole('button', { name: 'Link business term', exact: true })
      await expect(termPicker).toBeDisabled()
      await expect(linkTerm).toBeDisabled()
      await glossaryPicker.click()
      await page.getByRole('searchbox', { name: 'Search glossaries…' }).fill('customer')
      await page.getByRole('option', { name: 'Customer Glossary' }).click()
      await termPicker.click()
      await page.getByRole('searchbox', { name: 'Search business terms…' }).fill('customer')
      await expect(page.getByRole('option', { name: 'Active customer' })).toBeVisible()
      await expect(page.getByRole('option', { name: 'Customer record' })).toHaveCount(0)
      await page.getByRole('option', { name: 'Active customer' }).click()
      await definition.fill('Unsaved definition')
      await linkTerm.click()
      await expect(page.getByRole('alert')).toContainText('Business term could not be linked')
      await expect(termPicker).toContainText('Active customer')
      failTermLink = false
      await linkTerm.click()
      await expect(page.getByText('Business term linked.', { exact: true })).toBeVisible()
      expect(termLinkWrites).toEqual([{ asset_id: 5 }, { asset_id: 5 }])
      await expect(definition).toHaveValue('Unsaved definition')
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled()
      await expect(linkTerm).toBeDisabled()
      await definition.fill(editData.description)
      await page.screenshot({
        path: `${screenshots}/${theme}-${width}-business-term-link.png`,
        fullPage: true,
        animations: 'disabled',
      })

      // A refreshed editor lists saved links and can remove them without saving Asset details.
      await page.reload()
      const linkedTerms = page.getByRole('region', { name: 'Linked business terms' })
      await expect(linkedTerms.getByRole('link', { name: 'Active customer' })).toBeVisible()
      await linkedTerms.getByRole('button', { name: 'Remove link to Active customer' }).click()
      await expect(linkedTerms).toContainText('Business term link removed.')
      await expect(linkedTerms).toContainText('No business terms linked.')
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()

      const tagsCard = page.locator('.asset-tags-editor')
      await expect(tagsCard).toContainText('Workforce')
      failTagSearch = true
      await tagsCard.getByRole('combobox', { name: 'Add existing tags' }).click()
      const lookupError = page
        .getByRole('alert')
        .filter({ hasText: 'Options could not be loaded.' })
      await expect(lookupError).toBeVisible()
      failTagSearch = false
      await page.getByRole('button', { name: 'Retry', exact: true }).click()
      const tagSearch = page.getByRole('searchbox', { name: 'Search tags…', exact: true })
      await tagSearch.fill('not-a-real-tag')
      await expect(page.getByText('No available active tags match your search.')).toBeVisible()
      await tagSearch.fill('HR')
      await expect(page.getByRole('option', { name: 'HR', exact: true })).toBeVisible()
      await tagSearch.press('ArrowDown')
      await tagSearch.press('Enter')
      await expect(tagsCard).toContainText('HR')
      await tagsCard.getByRole('button', { name: 'Remove Workforce', exact: true }).click()
      // Tags join the existing discard protection before their assignment request is made.
      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      await page
        .getByRole('dialog', { name: 'Discard unsaved changes?' })
        .getByRole('button', { name: 'Continue editing' })
        .click()
      failTags = true
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      await expect(tagsCard.getByRole('alert')).toContainText('Tag save unavailable')
      await expect(tagsCard).toContainText('HR')
      failTags = false
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      await expect(page).toHaveURL(/#assets\/5$/)
      await openEdit(page)
      await expect(tagsCard).toContainText('HR')
      await expect(
        tagsCard.getByRole('button', { name: 'Remove Workforce', exact: true }),
      ).toHaveCount(0)
      await page.reload()
      await expect(tagsCard).toContainText('HR')
      expect(tagWrites).toEqual([{ tag_ids: [2], expected_tag_ids: [1] }])
      await tagsCard.getByRole('button', { name: 'Remove HR', exact: true }).click()
      await page.getByRole('button', { name: 'Save changes', exact: true }).click()
      await expect(page).toHaveURL(/#assets\/5$/)
      await openEdit(page)
      await expect(tagsCard).toContainText('No tags assigned.')
      expect(tagWrites[1]).toEqual({ tag_ids: [], expected_tag_ids: [2] })
      if (width === 1536 || width === 390) {
        assignedTags = Array.from({ length: 8 }, (_, index) => ({
          ...vocabulary[0],
          id: 20 + index,
          name:
            index === 0 ? 'LongTagName'.repeat(18) : `Workforce planning and governance ${index}`,
        }))
        await page.reload()
        await expect(tagsCard.locator('.tag-pill')).toHaveCount(8)
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        ).toBeTruthy()
        await page.screenshot({
          path: `${screenshots}/${theme}-${width}-wrapped-tags.png`,
          fullPage: true,
        })
        assignedTags = []
        await page.reload()
        await expect(tagsCard).toContainText('No tags assigned.')
      }

      if (currentUser.role === 'admin') {
        await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
        const dialog = page.getByRole('dialog', { name: 'Manage classification', exact: true })
        await dialog.getByRole('radio', { name: /^Confidential/ }).check()
        await dialog.getByRole('button', { name: 'Save classification', exact: true }).click()
        await expect(dialog).toHaveCount(0)
        await expect(page.locator('.classification-card')).toContainText('Confidential')
        await page.getByRole('button', { name: 'Manage classification', exact: true }).click()
        await dialog
          .getByRole('button', { name: 'Remove direct classification', exact: true })
          .click()
        await dialog.getByRole('button', { name: 'Confirm removal', exact: true }).click()
        await expect(dialog).toHaveCount(0)
        await expect(page.locator('.classification-card')).toContainText('Not assigned')
      } else {
        await expect(
          page.getByRole('button', { name: 'Manage classification', exact: true }),
        ).toHaveCount(0)
      }

      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(page).toHaveURL(/#assets\/5$/)
      await openEdit(page)
      await expect(definition).toBeVisible()
      await definition.fill('Updated customer relationship definition')
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled()
      // Narrow breadcrumbs expose intermediate ancestors through the accessible overflow menu.
      if (!(await page.getByRole('link', { name: 'Data assets', exact: true }).first().isVisible()))
        await page.locator('.app-breadcrumb summary').click()
      await page.getByRole('link', { name: 'Data assets', exact: true }).first().click()
      const discardDialog = page.getByRole('dialog', { name: 'Discard unsaved changes?' })
      await expect(discardDialog).toBeVisible()
      await discardDialog.getByRole('button', { name: 'Continue editing' }).click()
      await expect(page).toHaveURL(/#assets\/5\/edit$/)
      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      await expect(discardDialog).toBeVisible()
      await discardDialog.getByRole('button', { name: 'Discard changes' }).click()
      await expect(page).toHaveURL(/#assets\/5$/)

      await openEdit(page)
      const currentOwnerClear = page.getByRole('button', { name: 'Remove Alex Owner selection' })
      await currentOwnerClear.click()
      const ownerSearch = page.getByRole('combobox', { name: 'Data asset owner' })
      await ownerSearch.fill('Jane')
      const janeOption = page.getByRole('option', { name: 'Jane Doe jane@example.test' })
      await expect(janeOption).toBeVisible()
      await ownerSearch.press('ArrowDown')
      await ownerSearch.press('Enter')
      await expect(page.getByRole('button', { name: 'Remove Jane Doe selection' })).toBeVisible()
      await page
        .getByRole('textbox', { name: 'Definition' })
        .fill('Updated customer relationship definition')

      failSave = true
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(page.getByRole('alert')).toContainText('Invalid data asset update')
      await expect(page.getByRole('textbox', { name: 'Definition' })).toHaveValue(
        'Updated customer relationship definition',
      )
      failSave = false
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(page).toHaveURL(/#assets\/5$/)
      await expect(page.getByText('Data asset changes saved.')).toBeVisible()
      await expect(page.getByText('Updated customer relationship definition')).toBeVisible()
      await page.getByRole('tab', { name: 'Ownership' }).click()
      await expect(page.getByRole('link', { name: "View Jane Doe's profile" })).toBeVisible()

      await openEdit(page)
      await page.getByRole('button', { name: 'Remove Jane Doe selection' }).click()
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(page).toHaveURL(/#assets\/5$/)
      await page.getByRole('tab', { name: 'Ownership' }).click()
      await expect(
        page.getByText('No Data Owner is assigned to this asset or its ancestors.'),
      ).toBeVisible()

      await page.setViewportSize({ width: 390, height: 844 })
      await page.evaluate(() => {
        document.documentElement.dataset.theme = 'dark'
      })
      await openEdit(page)
      await expect(page.getByRole('heading', { name: 'Edit data asset' })).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      ).toBeTruthy()

      const artifactDir = process.env.E2E_ARTIFACT_DIR
      if (artifactDir) {
        await mkdir(artifactDir, { recursive: true })
        await page.screenshot({
          path: `${artifactDir}/data-asset-edit-mobile-dark.png`,
          fullPage: true,
          animations: 'disabled',
        })
      }
      expect(writes).toEqual([
        {
          description: 'Updated customer relationship definition',
          data_owner_id: 8,
        },
        { data_owner_id: null },
      ])
      // A revocation disables writes while preserving the draft until the user chooses to leave.
      access = false
      await page.getByRole('textbox', { name: 'Definition' }).fill('Revoked custody must not save')
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(
        page.getByRole('status').filter({ hasText: 'Contributions are unavailable' }).first(),
      ).toBeVisible()
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()
      await expect(page.getByRole('textbox', { name: 'Definition' })).toHaveValue(
        'Revoked custody must not save',
      )
      await privateAccessMode(page)
      await page.goto('/#assets/5')
      // Unsaved edits retain the existing discard confirmation even after custody is revoked.
      await page
        .getByRole('dialog', { name: 'Discard unsaved changes?' })
        .getByRole('button', { name: 'Discard changes' })
        .click()
      await expect(page.getByRole('heading', { name: 'Active marker' })).toBeVisible()
      await page.getByRole('button', { name: 'Actions' }).click()
      await expect(page.getByRole('menuitem', { name: 'Edit asset' })).toHaveCount(0)
      expect(pageErrors).toEqual([])
    })

test('edit route denies readers', async ({ page }) => {
  const user = {
    id: 2,
    username: 'reader',
    firstname: 'Read',
    lastname: 'Only',
    email: 'reader@example.test',
    domain_id: null,
    role: 'guest',
    roles_and_responsibilities: [],
  }
  await page.route('**/api/**', async (route) => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname === '/api/auth/session') return route.fulfill({ json: user })
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await privateAccessMode(page)
  await page.goto('/#assets/5/edit')
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible()
  await expect(page.locator('#asset-details-form')).toHaveCount(0)
})
