"""Run against a disposable Hub preview. Supply [[name,completed_count],...] on stdin."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def check(base, members):
    with sync_playwright() as pw:
        edge = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
        browser = pw.chromium.launch(**({'executable_path': str(edge)} if edge.exists() else {}))
        page = browser.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(base+'/quest-log?mode=all')
        page.wait_for_selector('#quest-list .quest-entry')
        page.select_option('#discovery-view', 'chains')
        page.fill('#quest-search', '155')
        page.press('#quest-search', 'Enter')
        page.locator('.story-title').first.press('Enter')
        page.wait_for_selector('.story-step')
        assert page.locator('.story-step').count() == 7
        assert 'Minimum level 14' in page.inner_text('#discovery-content')
        for name,_ in members:
            page.select_option('#discovery-character', name)
            page.wait_for_selector('.story-step .story-mark')
            assert page.input_value('#quest-search') == '155'
            assert page.locator('.story-step').count() == 7
        page.get_by_text('← Back to results').click()
        page.click('#quest-search-clear')
        page.select_option('#discovery-view', 'quests')
        page.select_option('#discovery-progress', 'completed')
        for name,_ in members[::-1]:
            page.select_option('#discovery-character', name)
        page.wait_for_function("expected => document.querySelector('#quest-count').textContent===expected",
                               arg=f'{members[0][1]:,} quests')
        page.select_option('#discovery-progress','all')
        page.select_option('#discovery-view','chains')
        page.check('#discovery-hide')
        page.fill('#quest-search','783')
        page.press('#quest-search','Enter')
        page.locator('.story-title').first.click()
        page.locator('.story-links button').filter(has_text='#783 →').filter(has_text='#18').first.click()
        page.get_by_text('Chain #6',exact=True).wait_for()
        assert page.is_checked('#discovery-hide')
        assert page.input_value('#discovery-character')==members[0][0]
        page.locator('.story-links button').filter(has_text='#783 →').filter(has_text='#18').first.click()
        page.get_by_text('Chain #7',exact=True).wait_for()
        page.fill('#quest-search','171')
        page.press('#quest-search','Enter')
        page.get_by_text('No matches.',exact=False).wait_for()
        page.uncheck('#discovery-hide')
        page.locator('.story-title').first.wait_for()
        page.fill('#quest-search','zzznosuchquestzzz')
        page.press('#quest-search','Enter')
        page.get_by_text('No matches.',exact=False).wait_for()
        page.set_viewport_size(dict(width=390,height=850))
        page.fill('#quest-search','65')
        page.press('#quest-search','Enter')
        page.locator('.story-title').first.click()
        page.wait_for_selector('.story-step')
        assert page.locator('#discovery').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        page.select_option('#discovery-view','')
        page.wait_for_selector('#quest-list .quest-entry')
        page.locator('#quest-detail .quest-party-button').first.wait_for()
        page.click('#mode-completed')
        page.wait_for_selector('#quest-character')
        page.click('#mode-active')
        assert not errors,errors
        browser.close()
        print('Browser checks passed')


if __name__ == '__main__':
    check(sys.argv[1],json.load(sys.stdin))
