"""Chrome test of the actual embedding UI, WebGPU Worker and IndexedDB integration."""
import base64
import json
import time


def run_download_states(client, origin, screenshots=None):
    def evaluate(expression):
        result = client.call('Runtime.evaluate', {'expression': expression, 'awaitPromise': True, 'returnByValue': True})
        if 'exceptionDetails' in result:
            raise AssertionError(result['exceptionDetails'])
        return result.get('result', {}).get('value')

    def wait_state(label, disabled, status=None):
        expression = """(() => {
            const status = %s;
            const button = document.querySelector('#document-embedding-download');
            return button && button.textContent === %s && button.disabled === %s &&
                (status === null ? !document.querySelector('#document-embedding-status').textContent :
                document.querySelector('#document-embedding-status').textContent.includes(status));
        })()""" % (json.dumps(status), json.dumps(label), json.dumps(disabled))
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if evaluate(expression):
                return
            time.sleep(0.05)
        raise AssertionError(evaluate("""[document.querySelector('#document-embedding-download')?.outerHTML,
            document.querySelector('#document-embedding-status')?.textContent]"""))

    def go_to_settings(reload=False):
        path = origin + '#settings/document-search'
        if reload:
            client.call('Page.reload')
        else:
            client.call('Page.navigate', {'url': path})
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if evaluate("window.settingsUiV136?.category === 'document-search' && Boolean(document.querySelector('#document-embedding-model option'))"):
                break
            time.sleep(0.05)
        else:
            raise AssertionError('Meaning search settings did not open')
        evaluate("""Object.defineProperty(navigator, 'gpu', {configurable: true, value: {}});
            DocumentEmbedding.refresh()""")

    download = "document.querySelector('#document-embedding-download').click()"
    go_to_settings()
    wait_state('モデルをダウンロード', False)
    evaluate(f"uiUtilsV136.showCustomConfirm = async () => false; {download}")
    wait_state('モデルをダウンロード', False)
    evaluate("""(() => {
        uiUtilsV136.showCustomConfirm = async () => true;
        const NativeWorker = window.Worker;
        window.Worker = function(url, options) {
            if (!String(url).includes('document-embedding-worker.js')) return new NativeWorker(url, options);
            return {
                terminate() {},
                postMessage({id, spec}) {
                    window.finishEmbeddingDownload = async (success) => {
                        const cache = await caches.open(spec.cacheName);
                        if (success) await cache.put(spec.marker, new Response('ready'));
                        this.onmessage({data: {id, ...(success ? {} : {error: '受信エラー'})}});
                    };
                }
            };
        };
    })()""")
    evaluate(download)
    wait_state('ダウンロード中…', True, 'モデルをダウンロードしています')
    evaluate('finishEmbeddingDownload(false)')
    wait_state('モデルをダウンロード', False, 'モデルをダウンロードできませんでした')
    evaluate(download)
    wait_state('ダウンロード中…', True, 'モデルをダウンロードしています')
    evaluate('finishEmbeddingDownload(true)')
    wait_state('ダウンロード済み', True)
    go_to_settings(reload=True)
    wait_state('ダウンロード済み', True)
    if screenshots:
        client.call('Emulation.setDeviceMetricsOverride', {
            'width': 390, 'height': 880, 'deviceScaleFactor': 1, 'mobile': True,
        })
        evaluate("""(async () => {
            document.querySelector('#releaseNotesDialog[open] .dialog-ok-btn')?.click();
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        })()""")
        assert not evaluate("Boolean(document.querySelector('dialog[open]'))")
        screenshots.mkdir(parents=True, exist_ok=True)
        result = client.call('Page.captureScreenshot', {'format': 'png'})
        (screenshots / 'mobile-light-embedding-downloaded.png').write_bytes(base64.b64decode(result['data']))
    evaluate("""(async () => {
        const NativeWorker = window.Worker;
        window.Worker = function(url, options) {
            if (!String(url).includes('document-embedding-worker.js')) return new NativeWorker(url, options);
            return {
                terminate() {},
                postMessage({id}) {
                    queueMicrotask(() => this.onmessage({data: {id, error: '初期化エラー'}}));
                }
            };
        };
        try {
            await DocumentEmbedding.score(
                [{documentId: 'fixture', chunks: [{id: 'chunk', text: '資料の内容'}]}],
                '検索語', new Map([['fixture', {versionId: 'v1', documentName: 'fixture.txt'}]]),
                new AbortController().signal
            );
        } finally {
            window.Worker = NativeWorker;
        }
    })()""")
    wait_state('ダウンロード済み', True, '意味検索モデルを利用できませんでした')
    evaluate("""uiUtilsV136.showCustomConfirm = async message => {
        if (!message.includes('資料の原本は残ります。')) throw new Error(message);
        return true;
    };
    document.querySelector('#document-embedding-remove').click()""")
    wait_state('モデルをダウンロード', False)
    assert evaluate("document.querySelector('#document-embedding-remove').disabled")
    evaluate("""Object.defineProperty(navigator, 'gpu', {configurable: true, value: undefined});
        DocumentEmbedding.refresh()""")
    wait_state('モデルをダウンロード', True, 'WebGPUを利用できません')
    return 'ALL PASSED (embedding download progress, failure, retry, reload and removal)'


def run(client, origin):
    def evaluate(expression):
        result = client.call('Runtime.evaluate', {'expression': expression, 'awaitPromise': True, 'returnByValue': True})
        if 'exceptionDetails' in result:
            details = result['exceptionDetails']
            raise AssertionError(details.get('exception', {}).get('description', details))
        return result.get('result', {}).get('value')

    def wait(expression, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = evaluate(expression)
            if value:
                return value
            time.sleep(0.25)
        raise AssertionError(evaluate("document.querySelector('#document-embedding-status')?.textContent"))

    client.call('Page.navigate', {'url': origin})
    wait("Boolean(window.appLogic && document.querySelector('#document-embedding-model option'))")
    client.call('Page.bringToFront')
    assert evaluate("navigator.gpu?.requestAdapter().then(Boolean)"), 'No WebGPU adapter'
    assert evaluate("caches.keys().then(keys => !keys.some(key => key.startsWith('chatai-embedding')))")
    evaluate("""(() => {
        uiUtilsV136.showCustomConfirm = async () => true;
        document.querySelector('#document-embedding-download').click();
    })()""")
    outcome = wait("""(() => {
        const button = document.querySelector('#document-embedding-download');
        const status = document.querySelector('#document-embedding-status').textContent;
        return button.textContent === 'ダウンロード済み' ? 'ready' : status.includes('ダウンロードできませんでした') ? status : '';
    })()""", 235)
    assert 'ダウンロードできませんでした' not in outcome, outcome

    # Fresh page/worker. The ready marker must be sufficient to reuse model weights.
    client.call('Page.reload')
    wait("window.appLogic && document.querySelector('#document-embedding-download')?.textContent === 'ダウンロード済み'")
    evaluation = evaluate("""(async () => {
        const fixtures = [
            ['断水時の受付', '蛇口から水が出ないときは、市の上水道緊急窓口に電話で連絡してください。'],
            ['道路の故障連絡', '舗装に大きな穴があるときは、道路管理課に場所と写真を提出します。'],
            ['配送設定・本番', 'delivery_retry_ms の値は 8400 です。保存後に配送サービスを再起動します。'],
            ['配送設定・試験', 'delivery_retry_ms の値は 4800 です。保存後に配送サービスを再起動します。'],
            ['西原駅の催し', '西原駅北口の音楽会は2027年5月12日に開催されます。'],
            ['東原駅の催し', '東原駅北口の音楽会は2027年5月21日に開催されます。'],
            ['返送の手引き', '注文品が到着時に壊れていた場合は、販売店に連絡して交換を申し込めます。'],
            ['レシピ', '焼き菓子の生地にはバターと卵黄を入れます。'],
            ['体育館', '市民体育館の利用には、受付で登録証の提示が必要です。']
        ];
        const queries = [
            ['家の水が突然止まった。どこに知らせればいい？', 0],
            ['でこぼこで危ない車道を見つけたら誰に知らせる？', 1],
            ['delivery_retry_ms 8400', 2],
            ['2027年5月21日 東原駅北口の音楽会', 5],
            ['届いた品が破損していたので、別の同じ品に替えたい', 6],
            ['月面の鉱物資源の観測方法', -1],
            ['クラゲの繁殖周期', -1]
        ];
        const entries = [];
        for (const [title, text] of fixtures) entries.push(await dbUtils.addLibraryDocument(new File([text], title + '.txt')));
        const database = await dbUtils.openDB();
        const getVectors = () => DocumentLibrary.request(database.transaction(DocumentLibrary.embeddingStore)
            .objectStore(DocumentLibrary.embeddingStore).getAll());
        const sources = new Map(entries.map(entry => [entry.id, { ...entry, documentName: entry.name }]));
        const indexes = [];
        for (const entry of entries) {
            const result = await DocumentSearch.previewDocument(entry);
            if (result.status !== 'ready') throw Error(result.message);
            indexes.push({ documentId: entry.id, chunks: result.chunks });
        }
        const rows = [];
        const rank = (items, target) => target < 0 ? items.length :
            items.findIndex(item => item.documentId === entries[target].id) + 1;
        for (const [query, target] of queries) {
            const lexical = (await DocumentSearch.searchDocuments(entries, query)).results;
            const semantic = await DocumentEmbedding.score(indexes, query, sources, new AbortController().signal);
            if (!semantic?.length) throw Error(document.querySelector('#document-embedding-status').textContent);
            const hybrid = DocumentSearch.rankHybrid(lexical, semantic, query, 6);
            rows.push({ query, target, keyword: rank(lexical, target), semantic: rank(semantic, target),
                hybrid: rank(hybrid, target), cosine: semantic[0].similarity, next: semantic[1]?.similarity });
        }
        const count = (await getVectors()).length;
        const oldEntry = entries[0];
        await dbUtils.replaceLibraryDocument(oldEntry.id, new File(['更新した原本。'], oldEntry.fileName));
        const vectors = await getVectors();
        const discarded = !vectors.some(value => value.key[0] === oldEntry.id);
        const settings = await dbUtils.getSetting('globalOtherSettings');
        const backup = await appLogic._prepareExportData({ backup: true });
        const persisted = JSON.parse(backup.metadataJson);
        await appLogic.updateGlobalOtherSetting('documentEmbeddingEnabled', false);
        const disabled = await DocumentEmbedding.score(indexes, queries[0][0], sources, new AbortController().signal);
        await appLogic.updateGlobalOtherSetting('documentEmbeddingEnabled', true);
        Object.defineProperty(navigator, 'gpu', { configurable: true, value: undefined });
        const fallback = await DocumentSearch.searchDocuments(entries.slice(2, 4), queries[2][0], { semantic: true });
        delete navigator.gpu;
        const NativeWorker = window.Worker;
        const toggle = document.querySelector('#document-embedding-enabled');
        toggle.checked = false;
        toggle.dispatchEvent(new Event('change'));
        await appLogic.updateGlobalOtherSetting('documentEmbeddingEnabled', true);
        window.Worker = function(url, options) {
            if (!String(url).includes('document-embedding-worker.js')) return new NativeWorker(url, options);
            return {
                terminate() {},
                postMessage({ id, action }) {
                    queueMicrotask(() => this.onmessage({ data: { id, ...(action === 'embed' && { error: 'simulated inference failure' }) } }));
                }
            };
        };
        let failedInference;
        try { failedInference = await DocumentSearch.searchDocuments(entries.slice(2, 4), queries[2][0], { semantic: true }); }
        finally { window.Worker = NativeWorker; }
        uiUtilsV136.showCustomConfirm = async () => true;
        document.querySelector('#document-embedding-remove').click();
        return { rows, count, discarded, enabled: settings.value.documentEmbeddingEnabled, disabled,
            backup: JSON.stringify(persisted).includes('library_embedding_vectors'),
            savedPreference: JSON.stringify(persisted).includes('"documentEmbeddingEnabled":true'),
            fallback: fallback.results[0]?.documentId === entries[2].id,
            failedInferenceFallback: failedInference.results[0]?.documentId === entries[2].id };
    })()""")
    assert evaluation['count'] == 9 and evaluation['discarded'], evaluation
    assert evaluation['enabled'] and evaluation['disabled'] is None and not evaluation['backup'], evaluation
    assert evaluation['fallback'] and evaluation['failedInferenceFallback'] and evaluation['savedPreference'], evaluation
    assert all(row['hybrid'] == (1 if row['target'] >= 0 else 0) for row in evaluation['rows']), evaluation
    wait("""(async () => !(await caches.keys()).some(key => key.startsWith('chatai-embedding')) &&
        await DocumentLibrary.request(state.db.transaction(DocumentLibrary.embeddingStore)
            .objectStore(DocumentLibrary.embeddingStore).count()) === 0)()""")
    return 'ALL PASSED embedding WebGPU/IndexedDB: ' + json.dumps(evaluation, ensure_ascii=False)
