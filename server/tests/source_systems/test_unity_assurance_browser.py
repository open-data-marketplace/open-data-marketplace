"""Focused governance presentation over a disposable PostgreSQL/API/Vite fixture."""

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.security import create_session_token
from app.data_products.model import DataProduct
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.data_products.test_release_schema_snapshot_mysql import (
    ScanWorld,
    publish_scanned,
)
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency_browser import free_port, ready

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_UNITY_ASSURANCE_BROWSER") != "1",
    reason="explicit isolated Playwright governance validation",
)

BROWSER = r"""
const {chromium}=require(process.env.REPO+'/client/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'chrome'});
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 await context.addCookies([{name:'marketplace_session',value:process.env.FIXTURE_TOKEN,url:process.env.BASE}]);
 const page=await context.newPage();page.setDefaultTimeout(30000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(process.env.BASE+'/#products/'+process.env.PRODUCT);
 await page.getByRole('heading',{name:'Assurance browser Product',exact:true}).waitFor();
 await page.getByRole('status',{name:'Published schema compatibility',exact:true}).waitFor();
 await page.screenshot({path:process.env.OUT+'/governance-broken-desktop.png'});
 await page.getByRole('tab',{name:'Releases',exact:true}).click();
 await page.getByText('Published releases are immutable and belong to this major-version entry only.',{exact:true}).waitFor();
 await page.getByRole('table').getByText('v1.0.0',{exact:true}).waitFor();
 await page.screenshot({path:process.env.OUT+'/immutable-release-history.png'});
 for(const [kind,id] of [['missing',process.env.ORIGINAL],['replacement',process.env.REPLACEMENT]]){
  await page.goto(process.env.BASE+'/#assets/'+id);
  await page.getByRole('heading',{name:'first',exact:true}).waitFor();
  if(kind==='missing')await page.getByText('Missing from source',{exact:true}).first().waitFor();
  else await page.getByText('Active',{exact:true}).first().waitFor();
  await page.screenshot({path:process.env.OUT+'/'+kind+'-desktop.png'});
  await page.setViewportSize({width:390,height:844});await page.emulateMedia({colorScheme:'dark'});
  await page.screenshot({path:process.env.OUT+'/'+kind+'-mobile-dark.png'});
  await page.setViewportSize({width:1440,height:900});await page.emulateMedia({colorScheme:'light'});
 }
 if(errors.length)throw Error(errors.join('\n'));
 await browser.close();
})().catch(e=>{console.error(e.message);process.exit(1)});
"""


def test_history_missing_replacement_and_compatibility(world, monkeypatch, tmp_path):
    # The browser reads actual application state and APIs; neither network routes nor UI data are mocked.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    db, _, admin, _, domains = world
    repo = Path(__file__).resolve().parents[3]
    output = Path(os.environ.get("UNITY_CONCURRENCY_BROWSER_OUTPUT", str(tmp_path)))
    output.mkdir(parents=True, exist_ok=True)
    with provider(world) as remote:
        for position, column in enumerate(remote["rows"][0]["columns"]):
            column.update(nullable=False, position=position)
        assert scan(world).status == "succeeded"
        original = next(a for a in assets(world) if a.name == "first")
        product = DataProduct(
            name="Assurance browser Product",
            definition="Fixture-owned immutable baseline",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domains[1].id,
            data_product_owner_id=admin.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        publish_scanned(ScanWorld(db, admin, [product]), original)
        db.commit()
        remote["rows"][0]["table_id"] = "replacement-browser-id"
        assert scan(world).status == "succeeded"
        replacement = next(
            a for a in assets(world) if a.name == "first" and a.status == "active"
        )
        schema = db.scalar(text("SELECT current_schema()"))
        assert schema.startswith("marketplace_fixture_")
        db.rollback()
        api, vite = free_port(), free_port()
        env = dict(
            os.environ,
            DB_NAME="marketplace_test",
            PGOPTIONS=f"-csearch_path={schema}",
            SYNC_WORKER_AUTOSTART="false",
            AI_MAPPING_WORKER_AUTOSTART="false",
        )
        processes, logs = [], []
        try:
            for command, cwd, name, extra in [
                (
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--reload",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(api),
                    ],
                    repo / "server",
                    "governance-api",
                    {},
                ),
                (
                    [
                        "npm",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(vite),
                    ],
                    repo / "client",
                    "governance-vite",
                    {"MARKETPLACE_API_TARGET": f"http://127.0.0.1:{api}"},
                ),
            ]:
                log = (output / (name + ".log")).open("w")
                logs.append(log)
                processes.append(
                    subprocess.Popen(
                        command,
                        cwd=cwd,
                        env={**env, **extra},
                        stdout=log,
                        stderr=log,
                        start_new_session=True,
                    )
                )
            ready(f"http://127.0.0.1:{api}/openapi.json", processes[0])
            ready(f"http://127.0.0.1:{vite}", processes[1])
            result = subprocess.run(
                ["node", "-e", BROWSER],
                env=dict(
                    env,
                    REPO=str(repo),
                    BASE=f"http://127.0.0.1:{vite}",
                    FIXTURE_TOKEN=create_session_token(admin.id),
                    OUT=str(output),
                    PRODUCT=str(product.id),
                    ORIGINAL=str(original.id),
                    REPLACEMENT=str(replacement.id),
                ),
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert result.returncode == 0, result.stderr
        finally:
            for process in processes:
                os.killpg(process.pid, signal.SIGTERM)
            for process in processes:
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            for log in logs:
                log.close()
