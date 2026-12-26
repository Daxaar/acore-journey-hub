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
        def check_graph(trigger, quest):
            trigger.press('Enter')
            page.wait_for_selector('#quest-chain-panel.chain-floating .chain-node[aria-pressed=true][data-quest-id="'+str(quest)+'"]')
            assert len(page.context.pages) == 1
            character = page.input_value('#discovery-character')
            if character:
                assert page.input_value('#chain-character') == character
                assert page.input_value('#chain-roster') == 'character'
            page.click('#chain-close')
            assert trigger.evaluate('el => document.activeElement === el')

        page.select_option('#discovery-view', 'chains')
        page.wait_for_selector('#discovery-next')
        for width,height in [(1280,720),(390,844),(1440,900)]:
            page.set_viewport_size(dict(width=width,height=height))
            page.locator('#quest-browser').evaluate("el=>el.scrollIntoView({block:'nearest'})")
            assert page.evaluate('''() => {
                const list=document.querySelector('#discovery-content');
                const pager=document.querySelector('#discovery-pages');
                const before=pager.getBoundingClientRect();
                list.scrollTop=list.scrollHeight;
                return list.scrollTop>0 && before.top===pager.getBoundingClientRect().top &&
                    before.bottom<=innerHeight && list.getBoundingClientRect().top>=0;
            }''')
        with page.expect_response(lambda r: '/api/quest-chains?' in r.url and 'sort=minimum' in r.url) as sorted_page:
            page.select_option('#discovery-sort', 'minimum')
        assert sorted_page.value.ok
        page.wait_for_selector('#discovery-next')
        page.click('#discovery-next')
        page.get_by_text('Page 2 of',exact=False).wait_for()
        assert page.locator('#discovery-content').evaluate('el=>el.scrollTop') == 0
        page.locator('.story-title').last.click()
        page.get_by_text('← Back to results').click()
        page.get_by_text('Page 2 of',exact=False).wait_for()
        assert page.locator('#discovery-content').evaluate('el=>el.scrollTop') > 0
        page.fill('#quest-search', '11479')
        page.press('#quest-search', 'Enter')
        icon = page.locator('[aria-label="Visualise chain for quest #11479"]')
        icon.locator('svg').wait_for()
        page.fill('[name=minimum_from]', '70')
        page.press('[name=minimum_from]', 'Enter')
        page.get_by_text('No matches.', exact=False).wait_for()
        page.fill('[name=minimum_from]', '69')
        page.fill('[name=recommended_to]', '71')
        page.press('[name=recommended_to]', 'Enter')
        icon.wait_for()
        page.fill('[name=recommended_to]', '70')
        page.press('[name=recommended_to]', 'Enter')
        page.get_by_text('No matches.', exact=False).wait_for()
        page.click('#clear-levels')
        icon.click()
        page.wait_for_selector('.chain-node[data-quest-id="11479"]')
        assert page.input_value('#chain-scope') == 'chain'
        assert page.locator('.chain-node').count() == 8
        page.select_option('#chain-scope', 'all')
        assert page.locator('.chain-node').count() == 30
        assert page.locator('.chain-member').count() == 8
        page.select_option('#chain-scope', 'chain')
        assert page.locator('#chain-accessible button').count() == 8
        page.click('#chain-close')
        page.fill('#quest-search', '155')
        page.press('#quest-search', 'Enter')
        check_graph(page.locator('.story-row [aria-haspopup=dialog]').first, 155)
        page.locator('.story-title').first.press('Enter')
        page.wait_for_selector('.story-step')
        assert page.locator('.story-step').count() == 7
        assert 'Minimum level 14' in page.inner_text('#discovery-content')
        for name,_ in members:
            page.select_option('#discovery-character', name)
            page.wait_for_selector('.story-step .story-mark')
            assert page.input_value('#quest-search') == '155'
            assert page.locator('.story-step').count() == 7
        check_graph(page.locator('#discovery-content > .story-actions button').first, 65)
        page.get_by_text('← Back to results').click()
        page.select_option('#discovery-view', 'quests')
        check_graph(page.locator('.story-row [aria-haspopup=dialog]').first, 155)
        page.locator('.story-title').first.click()
        check_graph(page.locator('#discovery-content > .story-actions [aria-haspopup=dialog]').first, 155)
        page.click('#quest-search-clear')
        assert not page.is_checked('#discovery-show-seasonal')
        page.check('#discovery-show-seasonal')
        page.select_option('#discovery-progress', 'completed')
        for name,_ in members[::-1]:
            page.select_option('#discovery-character', name)
        page.wait_for_function("expected => document.querySelector('#quest-count').textContent===expected",
                               arg=f'{members[0][1]:,} quests')
        page.select_option('#discovery-progress','all')
        page.select_option('#discovery-view','chains')
        page.uncheck('#discovery-show-seasonal')
        page.fill('#quest-search','783')
        page.press('#quest-search','Enter')
        page.locator('.story-title').first.click()
        page.locator('.story-links button').filter(has_text='#783 →').filter(has_text='#18').first.click()
        page.get_by_text('Chain #6',exact=True).wait_for()
        check_graph(page.locator('.story-links [aria-label="Visualise chain for quest #783"]').first, 783)
        assert not page.is_checked('#discovery-show-seasonal')
        assert page.input_value('#discovery-character')==members[0][0]
        page.locator('.story-links button').filter(has_text='#783 →').filter(has_text='#18').first.click()
        page.get_by_text('Chain #7',exact=True).wait_for()
        page.fill('#quest-search','171')
        page.press('#quest-search','Enter')
        page.get_by_text('No matches.',exact=False).wait_for()
        page.check('#discovery-show-seasonal')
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
        page.fill('#quest-search', '65')
        page.press('#quest-search', 'Enter')
        page.click('.quest-entry[data-quest-id="65"]')
        page.click('#quest-chain-button')
        page.wait_for_selector('#quest-chain-panel .chain-node')
        page.click('#chain-close')
        page.click('#mode-completed')
        page.wait_for_selector('#quest-character')
        page.click('#mode-active')
        assert not errors,errors
        browser.close()
        print('Browser checks passed')


if __name__ == '__main__':
    check(sys.argv[1],json.load(sys.stdin))
