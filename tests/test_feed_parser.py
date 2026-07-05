from datetime import UTC, datetime

from telbot_agent.feed_parser import parse_feed


def test_parse_rss_entry_with_pub_date():
    xml = """
<rss version="2.0">
  <channel>
    <item>
      <title>Scaling Kafka Consumers</title>
      <link>https://example.com/kafka</link>
      <pubDate>Thu, 02 Jul 2026 09:30:00 GMT</pubDate>
      <description>Consumer group lessons.</description>
      <guid>kafka-1</guid>
    </item>
  </channel>
</rss>
"""

    entries = parse_feed(xml, source_name="Example Engineering")

    assert len(entries) == 1
    assert entries[0].title == "Scaling Kafka Consumers"
    assert entries[0].url == "https://example.com/kafka"
    assert entries[0].published_at == datetime(2026, 7, 2, 9, 30, tzinfo=UTC)
    assert entries[0].summary == "Consumer group lessons."
    assert entries[0].source_name == "Example Engineering"


def test_parse_atom_entry_with_updated_timestamp_and_content():
    xml = """
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Agentic Coding Loops</title>
    <link href="https://example.com/agents" />
    <updated>2026-07-02T10:15:00Z</updated>
    <content>Testing agent workflows.</content>
  </entry>
</feed>
"""

    entries = parse_feed(xml, source_name="Example AI")

    assert len(entries) == 1
    assert entries[0].title == "Agentic Coding Loops"
    assert entries[0].url == "https://example.com/agents"
    assert entries[0].published_at == datetime(2026, 7, 2, 10, 15, tzinfo=UTC)
    assert entries[0].content == "Testing agent workflows."


def test_parse_atom_prefers_alternate_link_over_enclosure_and_self():
    xml = """
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Podcast Episode</title>
    <link rel="self" href="https://example.com/entry.atom" />
    <link rel="enclosure" href="https://example.com/episode.mp3" />
    <link rel="alternate" href="https://example.com/episode" />
    <updated>2026-07-02T10:15:00Z</updated>
  </entry>
</feed>
"""

    entries = parse_feed(xml, source_name="Example AI")

    assert entries[0].url == "https://example.com/episode"


def test_parse_entry_without_timestamp_keeps_none_for_strict_filtering():
    xml = """
<rss version="2.0">
  <channel>
    <item>
      <title>No Date</title>
      <link>https://example.com/no-date</link>
    </item>
  </channel>
</rss>
"""

    entries = parse_feed(xml, source_name="Example")

    assert entries[0].published_at is None
