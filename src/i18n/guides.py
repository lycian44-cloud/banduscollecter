from __future__ import annotations

from src.i18n import get_language, t


def usage_guide_html(version: str) -> str:
    lang = get_language()
    bodies = {
        "ko": f"""
        <h2>밴드 게시글 수집기 사용방법</h2>
        <p>지정 기간의 네이버 Band 게시글을 수집해 엑셀로 저장합니다. (버전 v{version})</p>
        <h3>1. 기본 준비</h3>
        <ol>
          <li><b>BAND_ID</b> 입력 — 예: <code>68854565</code> (대한민국 구석구석)</li>
          <li><b>START_DATE</b> / <b>END_DATE</b> 설정. 오늘까지면 「종료일=최신」 체크</li>
          <li>필요 시 <b>KEYWORDS</b>, <b>AUTHORS</b> 입력 (쉼표 구분)</li>
        </ol>
        <h3>2. 로그인 (권장)</h3>
        <ol>
          <li><b>로그인 브라우저 열기</b></li>
          <li>브라우저에서 Band 로그인 후 게시글 목록까지 이동</li>
          <li><b>세션 저장</b></li>
        </ol>
        <h3>3. 수집 실행</h3>
        <ol>
          <li>권장: <b>post_id 순차 감소 수집</b> ON</li>
          <li><b>수집 실행</b> → 로그 확인 → <b>결과 파일 폴더 열기</b></li>
        </ol>
        <h3>4. 결과물</h3>
        <ul>
          <li><code>output/report_*.xlsx</code></li>
          <li><code>output/images/...</code></li>
          <li><code>output/run_log.txt</code></li>
        </ul>
        <h3>5. QnA 게시판</h3>
        <p>상단의 <b>QnA 게시판</b>은 목록에서 글을 고르고, 글쓰기에서 공개·비공개와 수정·삭제용 비밀번호를 정합니다. 답글도 같은 방식으로 등록합니다. 새 글이 올라오면 관리자에게 내용이 메일로 전달됩니다.</p>
        """,
        "en": f"""
        <h2>How to use Band Post Collector</h2>
        <p>Collect Naver Band posts for a date range and export to Excel. (v{version})</p>
        <h3>1. Basics</h3>
        <ol>
          <li>Enter <b>BAND_ID</b> — e.g. <code>68854565</code></li>
          <li>Set <b>START_DATE</b> / <b>END_DATE</b> (or End date = today)</li>
          <li>Optional <b>KEYWORDS</b>, <b>AUTHORS</b> (comma-separated)</li>
        </ol>
        <h3>2. Login (recommended)</h3>
        <ol>
          <li><b>Open login browser</b></li>
          <li>Sign in to Band and open the post list</li>
          <li><b>Save session</b></li>
        </ol>
        <h3>3. Collect</h3>
        <ol>
          <li>Recommended: enable <b>post_id decrement collect</b></li>
          <li><b>Start collect</b> → check logs → <b>Open results folder</b></li>
        </ol>
        <h3>4. Outputs</h3>
        <ul>
          <li><code>output/report_*.xlsx</code></li>
          <li><code>output/images/...</code></li>
          <li><code>output/run_log.txt</code></li>
        </ul>
        <h3>5. Q&amp;A board</h3>
        <p>Use <b>Q&amp;A board</b> at the top to choose a post from the list, write a public or private post, and set a password for later edits or deletes. Replies work the same way. New posts are emailed to the admin.</p>
        """,
        "ja": f"""
        <h2>Band 投稿コレクターの使い方</h2>
        <p>指定期間の Naver Band 投稿を収集し、Excel に保存します。(v{version})</p>
        <h3>1. 準備</h3>
        <ol>
          <li><b>BAND_ID</b> を入力（例: <code>68854565</code>）</li>
          <li><b>START_DATE</b> / <b>END_DATE</b> を設定（今日までなら終了日=今日）</li>
          <li>必要なら <b>KEYWORDS</b> / <b>AUTHORS</b>（カンマ区切り）</li>
        </ol>
        <h3>2. ログイン（推奨）</h3>
        <ol>
          <li><b>ログインブラウザを開く</b></li>
          <li>Band にログインし投稿一覧へ移動</li>
          <li><b>セッション保存</b></li>
        </ol>
        <h3>3. 収集</h3>
        <ol>
          <li>推奨: <b>post_id 順減収集</b> ON</li>
          <li><b>収集実行</b> → ログ確認 → <b>結果フォルダを開く</b></li>
        </ol>
        """,
        "zh": f"""
        <h2>Band 帖子收集器使用方法</h2>
        <p>按日期范围采集 Naver Band 帖子并导出 Excel。(v{version})</p>
        <h3>1. 准备</h3>
        <ol>
          <li>输入 <b>BAND_ID</b>（例：<code>68854565</code>）</li>
          <li>设置 <b>START_DATE</b> / <b>END_DATE</b>（或结束日=今天）</li>
          <li>可选 <b>KEYWORDS</b> / <b>AUTHORS</b>（逗号分隔）</li>
        </ol>
        <h3>2. 登录（推荐）</h3>
        <ol>
          <li><b>打开登录浏览器</b></li>
          <li>登录 Band 并打开帖子列表</li>
          <li><b>保存会话</b></li>
        </ol>
        <h3>3. 采集</h3>
        <ol>
          <li>推荐开启 <b>按 post_id 递减采集</b></li>
          <li><b>开始采集</b> → 查看日志 → <b>打开结果文件夹</b></li>
        </ol>
        """,
    }
    if lang in bodies:
        return bodies[lang]
    return f"""
    <h2>{t('dialog.usage_title')}</h2>
    <p>Band Post Collector v{version}</p>
    <h3>1</h3>
    <ol>
      <li>BAND_ID (e.g. 68854565)</li>
      <li>START_DATE / END_DATE</li>
      <li>KEYWORDS / AUTHORS (optional)</li>
    </ol>
    <h3>2</h3>
    <ol>
      <li>{t('btn.login_open')}</li>
      <li>Sign in on Band → post list</li>
      <li>{t('btn.login_save')}</li>
    </ol>
    <h3>3</h3>
    <ol>
      <li>{t('chk.post_id_decrement')}</li>
      <li>{t('btn.run')} → {t('btn.open_report')}</li>
    </ol>
    <h3>4</h3>
    <ul>
      <li><code>output/report_*.xlsx</code></li>
      <li><code>output/images/...</code></li>
      <li><code>output/run_log.txt</code></li>
    </ul>
    """


def developer_contact_html(version: str) -> str:
    lang = get_language()
    email = "Lycian44@gmail.com"
    if lang == "ko":
        return f"""
        <h2>개발자 문의</h2>
        <p>버전 v{version}</p>
        <p>프로그램 <b>개선 사항</b>이나 <b>오류 내용</b>을 전달하실 때는 아래 이메일로 연락 바랍니다.</p>
        <p><b>이메일:</b> <a href="mailto:{email}">{email}</a></p>
        <p>가능하면 버전, 발생 시각, 오류 메시지, <code>output/run_log.txt</code>(개인정보 제외)를 함께 보내 주세요.</p>
        <hr>
        <h3>English</h3>
        <p>For <b>improvement suggestions</b> or <b>bug reports</b>, please contact
        <a href="mailto:{email}">{email}</a>.</p>
        """
    return f"""
    <h2>{t('dialog.contact_title')}</h2>
    <p>{t('label.version', version=version)}</p>
    <p>For <b>improvement suggestions</b> or to report <b>errors/bugs</b>, please contact:</p>
    <p><b>Email:</b> <a href="mailto:{email}">{email}</a></p>
    <p>Please include app version, what you were doing, error text, and <code>output/run_log.txt</code>
    (with personal data removed).</p>
    <hr>
    <p><b>한국어:</b> 개선사항·오류 제보는 <a href="mailto:{email}">{email}</a> 으로 연락 바랍니다.</p>
    """
