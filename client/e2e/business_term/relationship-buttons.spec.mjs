import { test, expect } from '../fixtures/browser.mjs'

for (const kind of ['business_term', 'business_object', 'business_attribute'])
  for (const width of kind === 'business_term'
    ? [1920, 1440, 768, 720, 390]
    : [1440, 768, 720, 390])
    for (const theme of ['light', 'dark'])
      test(`${kind}: contextual criticality, ${width}px ${theme}`, async ({ page }) => {
        // Isolated catalogue responses keep presentation checks away from shared application data.
        const user = {
          id: 1,
          username: 'reviewer',
          firstname: 'UI',
          lastname: 'Reviewer',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        }
        const glossary = {
          id: 34,
          name: 'Applications & Services',
          domain_id: 10,
          glossary_owner_id: 1,
          status: 'public',
        }
        const term = {
          id: 261,
          kind,
          glossary_id: 34,
          parent_id: null,
          name: 'Customer Address',
          definition: 'The address used to contact a customer.',
          status: 'published',
          current: true,
          version: 1,
          archived: false,
          business_term_owner_id: 1,
          published_revision_id: 301,
          working_revision_id: null,
          row_version: 3,
          created_at: '2026-10-20T10:00:00Z',
          updated_at: '2026-10-20T10:00:00Z',
        }
        const target = {
          ...term,
          id: 262,
          kind: 'business_attribute',
          name: 'Street Name',
          definition: 'The officially recognized name of a street as part of an address.',
        }
        const alternative = { ...target, id: 263, name: 'Street Name Prefix' }
        const type = {
          id: 5,
          glossary_id: 34,
          key: 'has_attribute',
          label: 'has attribute',
          inverse_label: 'is attribute of',
          description: 'Indicates that the subject has the attribute as a characteristic.',
          state: 'active',
          allow_self: false,
          hierarchical: false,
          acyclic: false,
          row_version: 1,
        }
        const initial = {
          id: 100,
          direction: 'outgoing',
          subject_term_id: 261,
          subject_name: term.name,
          subject_kind: kind,
          subject_glossary_id: 34,
          relationship_type_id: 5,
          type_label: type.label,
          type_inverse_label: type.inverse_label,
          object_term_id: 262,
          object_name: target.name,
          object_kind: target.kind,
          object_glossary_id: 34,
          owning_glossary_id: 34,
          state: 'published',
          pending_retirement: false,
          is_critical: true,
          row_version: 2,
        }
        const incoming = [
          {
            ...initial,
            id: 98,
            direction: 'incoming',
            subject_term_id: 270,
            subject_name: 'Customer Profile',
            object_term_id: 261,
            object_name: term.name,
            object_kind: kind,
          },
          {
            ...initial,
            id: 99,
            direction: 'incoming',
            subject_term_id: 271,
            subject_name: 'Corporate Address',
            object_term_id: 261,
            object_name: term.name,
            object_kind: kind,
            is_critical: false,
          },
        ]
        let rows = [{ ...initial }, ...incoming]
        const writes = []
        // 720×450 CSS pixels also exercises the reflow available at 200% on a 1440×900 display.
        await page.setViewportSize({
          width,
          height: width === 1920 ? 1080 : width === 720 ? 450 : 900,
        })
        await page.addInitScript(
          (value) => localStorage.setItem('marketplace-appearance', value),
          theme,
        )
        // Fixture rows stand in for the server-owned eligibility scope.
        const assets = [
          {
            id: 501,
            name: 'customer_address',
            qualified_name: 'banking.customer.customer_address',
            asset_type_id: 1,
            asset_type: 'Table',
            asset_type_code: 'table',
            can_remove: true,
          },
          {
            id: 502,
            name: 'address_line_1',
            qualified_name: 'banking.customer.customer_address.address_line_1',
            asset_type_id: 2,
            asset_type: 'Column',
            asset_type_code: 'column',
            can_remove: true,
          },
          {
            id: 503,
            name: 'address_reference',
            qualified_name: 'banking.address_reference',
            asset_type_id: 3,
            asset_type: 'Schema',
            asset_type_code: 'schema',
            can_remove: true,
          },
        ]
        let linkedAssetIds = [503]
        await page.route('**/api/**', async (route) => {
          const url = new URL(route.request().url())
          const path = url.pathname.replace(/^\/api/, '')
          const method = route.request().method()
          if (path === '/config/public')
            return route.fulfill({
              json: {
                access_mode: 'private',
                authentication_enabled: true,
                registration_enabled: true,
              },
            })
          if (path === '/auth/session') return route.fulfill({ json: user })
          if (path === '/asset-types')
            return route.fulfill({
              json: {
                items: assets.map((asset) => ({ id: asset.asset_type_id, name: asset.asset_type })),
                total: assets.length,
              },
            })
          if (path === '/business-terms/261/asset-mapping-picker') {
            if (method === 'POST') {
              const { asset_ids } = route.request().postDataJSON()
              expect(asset_ids).toEqual([501, 502])
              linkedAssetIds.push(...asset_ids)
              return route.fulfill({ status: 201, json: [] })
            }
            const linked = url.searchParams.get('linked') === 'true'
            const type = url.searchParams.get('asset_type_id')
            const search = url.searchParams.get('search') ?? ''
            return route.fulfill({
              json: {
                items: assets.filter(
                  (asset) =>
                    linkedAssetIds.includes(asset.id) === linked &&
                    (!type || String(asset.asset_type_id) === type) &&
                    asset.name.includes(search),
                ),
                has_more: false,
              },
            })
          }
          if (path === '/business-terms/261/asset-mappings/501' && method === 'DELETE') {
            linkedAssetIds = linkedAssetIds.filter((id) => id !== 501)
            return route.fulfill({ status: 204 })
          }
          if (path === '/business-terms/261') return route.fulfill({ json: term })
          if (path === '/business-terms/262') return route.fulfill({ json: target })
          if (path === '/business-terms/263') return route.fulfill({ json: alternative })
          if (path === '/business-terms/261/published')
            return route.fulfill({ json: { ...term, id: 301, parent_id: null, properties: [] } })
          if (path === '/business-terms/261/revisions') return route.fulfill({ json: [] })
          if (path === '/business-terms/261/relationships/100' && method === 'PUT') {
            writes.push({
              body: route.request().postDataJSON(),
              version: route.request().headers()['if-match'],
            })
            rows = [
              { ...initial, pending_retirement: true },
              {
                ...initial,
                ...route.request().postDataJSON(),
                id: 101,
                state: 'draft',
                replaces_relationship_id: 100,
              },
              ...incoming,
            ]
            term.working_revision_id = 302
            return route.fulfill({ json: rows[1] })
          }
          if (path === '/business-terms/261/relationships' && method === 'POST') {
            writes.push({ body: route.request().postDataJSON() })
            const draft = {
              ...initial,
              ...route.request().postDataJSON(),
              id: 102,
              object_name: alternative.name,
              state: 'draft',
            }
            rows.push(draft)
            term.working_revision_id = 302
            return route.fulfill({ status: 201, json: draft })
          }
          if (path === '/business-terms/261/relationships') return route.fulfill({ json: rows })
          if (path === '/business-terms/relationship-targets')
            return route.fulfill({
              json: [target, alternative].filter((item) =>
                item.name.toLowerCase().includes((url.searchParams.get('q') ?? '').toLowerCase()),
              ),
            })
          if (path === '/glossaries/relationship-targets') return route.fulfill({ json: [] })
          if (path === '/glossaries/34') return route.fulfill({ json: glossary })
          if (path === '/glossaries') return route.fulfill({ json: [glossary] })
          if (path === '/glossaries/34/relationship-types') return route.fulfill({ json: [type] })
          if (path === '/domains/10')
            return route.fulfill({
              json: { id: 10, name: 'Information Technology', functional_owner_id: 1 },
            })
          if (path === '/users/identities') return route.fulfill({ json: [user] })
          if (path === '/authorization/capabilities')
            return route.fulfill({
              json: {
                resource_type: url.searchParams.get('resource_type'),
                create: true,
                edit: true,
                archive: true,
                restore: true,
                manage_relationships: true,
              },
            })
          if (path === '/comments/entities/business_term/261/permissions')
            return route.fulfill({
              json: { can_read: true, can_post: true, can_moderate: true },
            })
          if (path === '/tags/entities/business_term/261/permissions')
            return route.fulfill({ json: { can_assign: false, contexts: [] } })
          if (path === '/tags/entities/business_term/261')
            return route.fulfill({ json: { items: [], total: 0 } })
          if (path === '/comments/entities/business_term/261')
            return route.fulfill({
              json: {
                items: [],
                total: 0,
                comment_count: 0,
                viewer_id: 1,
                viewer_name: 'UI Reviewer',
                can_post: true,
              },
            })
          if (path === '/agent/readiness') return route.fulfill({ json: { ready: false } })
          return route.fulfill({ status: 404, json: { detail: 'No fixture for this request.' } })
        })
        // The editor keeps the form and draft actions available while directions change.
        if (kind === 'business_term') {
          const pageErrors = []
          page.on('pageerror', (error) => pageErrors.push(error.message))
          await page.goto('/#business-terms/261/edit')
          await expect(page.getByRole('heading', { name: 'Edit business term' })).toBeVisible()
          // Guidance leads the sidebar in both reading order and visual layout.
          const sidebar = page.getByRole('complementary', {
            name: 'Business term information and guidance',
          })
          const headings = sidebar.getByRole('heading', { level: 2 })
          await expect(headings).toHaveText([
            'About this business term',
            'Additional information',
            'Term information',
          ])
          const guidance = await headings.nth(0).boundingBox()
          const termInfo = await headings.nth(2).boundingBox()
          expect(guidance.y).toBeLessThan(termInfo.y)
          await expect(page.locator('#business-term-name')).toHaveValue(term.name)
          await expect(page.locator('#business-term-definition')).toHaveValue(term.definition)
          await expect(page.getByRole('combobox', { name: 'Glossary', exact: true })).toBeDisabled()
          for (const id of [
            'kind',
            'name',
            'parent',
            'definition',
            'status',
            'owner',
            'change-reason',
          ])
            await expect(page.locator(`#business-term-${id}`)).toBeVisible()
          await expect(page.getByRole('button', { name: 'Save as draft' })).toBeVisible()
          await expect(
            page.getByRole('button', { name: 'Save changes', exact: true }),
          ).toBeVisible()
          await expect(page.getByRole('checkbox', { name: 'Show retired' })).toBeVisible()
          const outgoingTab = page.getByRole('tab', { name: /Outgoing relationships/ })
          const incomingTab = page.getByRole('tab', { name: /Incoming relationships/ })
          await expect(outgoingTab).toHaveAttribute('aria-selected', 'true')
          await expect(page.getByText('Corporate Address', { exact: true })).toBeHidden()
          await page.getByRole('button', { name: 'Add property' }).click()
          await expect(page.getByRole('textbox', { name: 'Property 1 name' })).toBeVisible()
          await expect(page.getByRole('textbox', { name: 'Property 1 value' })).toBeVisible()
          await page.getByRole('button', { name: 'Remove property 1' }).click()
          await outgoingTab.focus()
          await page.keyboard.press('ArrowRight')
          await expect(incomingTab).toBeFocused()
          await expect(incomingTab).toHaveAttribute('aria-selected', 'true')
          await expect(page.getByText('Corporate Address', { exact: true })).toBeVisible()
          await page.getByRole('button', { name: 'Add relationship', exact: true }).click()
          const editorDialog = page.getByRole('dialog', { name: 'Add relationship', exact: true })
          await expect(editorDialog).toBeVisible()
          await editorDialog.getByRole('button', { name: 'Cancel', exact: true }).click()
          await expect(outgoingTab).toHaveAttribute('aria-selected', 'true')
          await page.getByText('About criticality on relationships', { exact: true }).click()
          await expect(page.getByText(/Criticality indicates that/)).toBeVisible()
          await page.getByText('About criticality on relationships', { exact: true }).click()
          await expect(
            page.getByRole('button', { name: 'Actions for relationship to Street Name' }),
          ).toBeVisible()
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
          ).toBeLessThanOrEqual(width)
          await page.evaluate(() => window.scrollTo(0, 0))
          await page.screenshot({
            path: test.info().outputPath('compact-editor-viewport.png'),
          })
          // Show the entire composition without a sticky footer crossing the full-page capture.
          await page.screenshot({
            fullPage: true,
            style: 'footer.business-term-actions.business-term-actions--edit { position: static; }',
            path: test.info().outputPath('compact-editor.png'),
          })
          const linkedAssets = page.getByRole('region', { name: 'Linked data assets' })
          await expect(linkedAssets.getByRole('link', { name: 'address_reference' })).toBeVisible()
          await linkedAssets.getByRole('button', { name: 'Link data assets' }).click()
          const picker = page.getByRole('dialog', { name: 'Link data assets' })
          await expect(
            picker.getByRole('button', { name: 'Link assets', exact: true }),
          ).toBeDisabled()
          await expect(
            picker.getByRole('checkbox', { name: /customer_address banking/ }),
          ).toBeVisible()
          await expect(picker.getByText('address_reference', { exact: true })).toHaveCount(0)
          await picker.getByLabel('Search data assets').fill('customer')
          await expect(picker.getByRole('checkbox')).toHaveCount(1)
          await picker.getByRole('checkbox').check()
          await picker.getByLabel('Search data assets').fill('')
          await picker.getByLabel('Asset type').selectOption({ label: 'Column' })
          await expect(picker.getByRole('checkbox', { name: /address_line_1/ })).toBeVisible()
          await expect(picker.getByRole('checkbox')).toHaveCount(1)
          await picker.getByRole('checkbox').check()
          await expect(picker.getByText('2 selected')).toBeVisible()
          await page.screenshot({ path: test.info().outputPath('link-assets-picker.png') })
          await picker.getByRole('button', { name: 'Link 2 assets' }).click()
          await expect(picker).toBeHidden()
          await expect(linkedAssets.getByRole('link', { name: 'customer_address' })).toBeVisible()
          await expect(linkedAssets.getByRole('link', { name: 'address_line_1' })).toBeVisible()
          await linkedAssets.getByRole('button', { name: 'Actions for customer_address' }).click()
          await page.getByRole('menuitem', { name: 'Unlink asset' }).click()
          await page.getByRole('button', { name: 'Unlink', exact: true }).click()
          await expect(linkedAssets.getByRole('link', { name: 'customer_address' })).toHaveCount(0)
          await linkedAssets.scrollIntoViewIfNeeded()
          await page.screenshot({ path: test.info().outputPath('linked-assets.png') })
          expect(pageErrors).toEqual([])
        }
        await page.goto('/#business-terms/261')
        await expect(page.getByRole('heading', { name: term.name, exact: true })).toBeVisible()
        // The shared page frame keeps the breadcrumb on the same baseline as other detail pages.
        const hero = page.locator('.business-term-page > .entity-hero')
        const breadcrumbOffset = await hero.evaluate((element) => {
          const breadcrumb = element.querySelector('.app-breadcrumb')
          return {
            actual: breadcrumb.getBoundingClientRect().top - element.getBoundingClientRect().top,
            expected: parseFloat(getComputedStyle(element).getPropertyValue('--space-5')),
          }
        })
        expect(breadcrumbOffset.actual).toBe(breadcrumbOffset.expected)
        if (kind === 'business_term')
          await page.locator('.business-term-relationships-card > summary').click()
        const section = page.locator('.term-relationships')
        const add = section.getByRole('button', { name: 'Add relationship', exact: true })
        const actions = section.locator('[data-relationship-id="100"]').getByRole('button', {
          name: 'Actions for relationship to Street Name',
          exact: true,
        })
        const comment = page.getByRole('button', { name: 'Add comment', exact: true })

        // Match the actual comment control rather than a second handwritten style specification.
        const appearance = (button) =>
          button.evaluate((element) => {
            const style = getComputedStyle(element)
            return Object.fromEntries(
              [
                'minHeight',
                'padding',
                'border',
                'borderRadius',
                'fontSize',
                'fontWeight',
                'color',
                'backgroundColor',
              ].map((key) => [key, style[key]]),
            )
          })
        await expect(add).toBeVisible()
        expect(await appearance(add)).toEqual(await appearance(comment))
        await expect(add).toHaveCSS('min-height', '32px')
        if (width === 390)
          expect(
            await section
              .locator('.relationship-overview__header > div')
              .first()
              .evaluate((element) => element.getBoundingClientRect().width),
          ).toBeGreaterThan(150)
        for (const cell of await section.locator('tbody td').all())
          await expect(cell).toHaveCSS('vertical-align', 'middle')
        await expect(
          section.locator('[data-relationship-id="100"]').getByText('Critical', { exact: true }),
        ).toBeVisible()
        const incomingSection = section.getByRole('region', {
          name: 'Incoming relationships',
          exact: true,
        })
        await expect(incomingSection.getByText('Corporate Address', { exact: true })).toBeVisible()
        await expect(incomingSection.getByText('Not critical', { exact: true })).toBeVisible()
        await expect(incomingSection.getByText('Critical', { exact: true })).toBeVisible()
        await expect(incomingSection.getByRole('button')).toHaveCount(0)
        await page.keyboard.press('Tab')
        await add.focus()
        await expect(add).toBeFocused()
        await expect(add).toHaveCSS('outline-style', 'solid')
        await section.screenshot({ path: test.info().outputPath('relationships.png') })
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
          width,
        )
        await actions.click()
        await page.getByRole('menuitem', { name: /^Edit relationship/ }).click()
        const edit = page.getByRole('dialog', { name: 'Edit relationship', exact: true })
        await expect(edit).toBeVisible()
        await expect(edit.getByLabel('Yes', { exact: true })).toBeChecked()
        await expect(edit.locator('#relationship-type')).toBeDisabled()
        await expect(edit.getByRole('button', { name: 'Save changes', exact: true })).toBeDisabled()
        await edit.getByLabel('No', { exact: true }).check()
        await edit.getByRole('button', { name: 'Save changes', exact: true }).click()
        await expect(edit).not.toBeVisible()
        expect(writes[0]).toEqual({
          body: { relationship_type_id: 5, object_term_id: 262, is_critical: false },
          version: '"2"',
        })
        await expect(
          section.locator('[data-relationship-id="100"]').getByText('Critical', { exact: true }),
        ).toBeVisible()
        await expect(
          section
            .locator('[data-relationship-id="101"]')
            .getByText('Not critical', { exact: true }),
        ).toBeVisible()
        await expect(actions).toBeFocused()

        await add.click()
        await expect(add).toBeDisabled()
        const dialog = page.getByRole('dialog', { name: 'Add relationship', exact: true })
        await expect(dialog).toBeVisible()
        await expect(dialog.getByLabel('No', { exact: true })).toBeChecked()
        const create = dialog.getByRole('button', { name: 'Create relationship', exact: true })
        await expect(create).toBeDisabled()
        await dialog.locator('#relationship-type').click()
        await page.getByRole('option', { name: /has attribute/ }).click()
        await dialog.locator('#relationship-target-search').fill('Street Name Prefix')
        await dialog
          .getByRole('radio', {
            name: 'Select Street Name Prefix from Applications & Services',
            exact: true,
          })
          .check()
        await dialog.getByLabel('Yes', { exact: true }).check()
        await expect(
          dialog.getByText('Context-specific classification', { exact: true }),
        ).toBeVisible()
        await expect(
          dialog.getByText('context of Customer Address.', { exact: false }),
        ).toBeVisible()
        await dialog.screenshot({ path: test.info().outputPath('relationship-dialog.png') })
        expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
        // The shared dialog traps focus and protects a criticality-only unsaved change.
        await create.focus()
        await page.keyboard.press('Tab')
        await expect(
          dialog.getByRole('button', { name: 'Close Add relationship', exact: true }),
        ).toBeFocused()
        await page.keyboard.press('Escape')
        const discard = page.getByRole('dialog', { name: 'Discard unsaved changes?', exact: true })
        await expect(discard).toBeVisible()
        await discard.getByRole('button', { name: 'Continue editing', exact: true }).click()
        await expect(dialog).toBeVisible()
        await create.click()
        await expect(dialog).not.toBeVisible()
        expect(writes[1].body).toEqual({
          relationship_type_id: 5,
          object_term_id: 263,
          is_critical: true,
        })
        await expect(
          section.locator('[data-relationship-id="102"]').getByText('Critical', { exact: true }),
        ).toBeVisible()
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
          width,
        )
      })
