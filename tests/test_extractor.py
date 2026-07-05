from datetime import UTC, datetime

from telbot_agent.extractor import extract_metadata_from_html, fallback_text


def test_extract_metadata_from_article_meta_tags():
    html = """
<html>
  <head>
    <meta property="og:title" content="Reliable ML Pipelines">
    <meta property="article:published_time" content="2026-07-02T09:00:00Z">
    <link rel="canonical" href="https://example.com/ml-pipelines">
  </head>
  <body><article><p>Build idempotent training jobs.</p></article></body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.title == "Reliable ML Pipelines"
    assert metadata.published_at == datetime(2026, 7, 2, 9, 0, tzinfo=UTC)
    assert metadata.canonical_url == "https://example.com/ml-pipelines"
    assert metadata.text == "Build idempotent training jobs."


def test_extract_metadata_from_json_ld_when_meta_missing():
    html = """
<html>
  <head>
    <script type="application/ld+json">
      {"headline": "Data Contracts", "datePublished": "2026-07-02T08:30:00Z"}
    </script>
  </head>
  <body><main><p>Schema changes need ownership.</p></main></body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.title == "Data Contracts"
    assert metadata.published_at == datetime(2026, 7, 2, 8, 30, tzinfo=UTC)
    assert metadata.text == "Schema changes need ownership."


def test_extract_text_keeps_headings_lists_and_quotes_inside_article():
    html = """
<html>
  <body>
    <article>
      <p>First paragraph.</p>
      <h2>Section heading</h2>
      <ul><li>List item</li></ul>
      <pre>code sample</pre>
      <blockquote>A quote.</blockquote>
    </article>
  </body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.text == "First paragraph. Section heading List item code sample A quote."


def test_extract_text_skips_nav_content_even_with_nested_script():
    html = """
<html>
  <body>
    <article>
      <nav><script>menu();</script>Home | About | Careers</nav>
      <p>Real content here.</p>
    </article>
  </body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.text == "Real content here."


def test_published_time_meta_is_not_overwritten_by_generic_date_tag():
    html = """
<html>
  <head>
    <meta property="article:published_time" content="2026-07-02T09:00:00Z">
    <meta name="date" content="2020-01-01T00:00:00Z">
  </head>
  <body><article><p>Content body words words words words words.</p></article></body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.published_at == datetime(2026, 7, 2, 9, 0, tzinfo=UTC)


def test_canonical_link_rel_is_case_insensitive_and_multi_valued():
    html = """
<html>
  <head><link rel="Canonical alternate" href="https://example.com/canon"></head>
  <body><article><p>Body.</p></article></body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.canonical_url == "https://example.com/canon"


def test_json_ld_prefers_article_types_and_supports_graph():
    html = """
<html>
  <head>
    <script type="application/ld+json">{}</script>
    <script type="application/ld+json">
      {"@graph": [
        {"@type": "Organization", "name": "Acme"},
        {"@type": "BlogPosting", "headline": "Real Headline", "datePublished": "2026-07-02T08:30:00Z"}
      ]}
    </script>
  </head>
  <body><main><p>Schema changes need ownership.</p></main></body>
</html>
"""

    metadata = extract_metadata_from_html(html)

    assert metadata.title == "Real Headline"
    assert metadata.published_at == datetime(2026, 7, 2, 8, 30, tzinfo=UTC)


def test_fallback_text_combines_feed_fields_without_duplicates():
    text = fallback_text(
        entry_title="Agentic Coding",
        entry_summary="Tool loops need tests.",
        entry_content="Tool loops need tests.",
    )

    assert text == "Agentic Coding\n\nTool loops need tests."
