import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup
from clean_site import Assets, PROVIDER, clean_html, clean_tree


class CleanerTests(unittest.TestCase):
    def test_banner_metadata_css_embedded_media_and_nested_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            page = Path("jobb/example.html")
            assets = Assets(root)
            raw = """<!doctype html><html lang="sv"><head>
            <!-- Page saved with SingleFile from https://example.wixsite.com/ -->
            <meta name="generator" content="Wix.com Website Builder">
            <link rel="canonical" href="https://example.wixsite.com/example">
            <style data-url="https://static.parastorage.com/style.css">
            :root{--wix-ads-height:34px;--sticky-offset:34px}
            .wixui-section{color:rgb(1,2,3);background:url('data:image/png;base64,YWJj')}
            </style></head><body><div id="WIX_ADS"><a href="https://wixharmony.com/">Byggd på Wix</a></div>
            <main class="wixui-section"><h1>Original svensk text</h1>
            <wow-image data-image-info='{"imageData":{"url":"https://static.wixstatic.com/media/a.png"}}'>
            <img src="data:image/png;base64,YWJj" alt="Original"></wow-image>
            <a href="../index.html">Hem</a>
            <script src="https://static.parastorage.com/runtime.js"></script>
            </main></body></html>"""
            result = clean_html(raw, page, assets)
            self.assertFalse(PROVIDER.search(result))
            soup = BeautifulSoup(result, "html.parser")
            self.assertEqual(soup.h1.get_text(), "Original svensk text")
            self.assertIsNone(soup.find(id="WIX_ADS"))
            self.assertEqual(soup.main["class"], ["siteui-section"])
            self.assertIn("--site-ads-height:0px", result)
            self.assertEqual(soup.find("a")["href"], "../index.html")
            self.assertEqual(len(list((root / "assets/media").glob("*.png"))), 1)
            self.assertTrue(soup.img["src"].startswith("../assets/media/"))
            self.assertIn("portfolio-image", result)
            self.assertEqual(soup.script["src"], "../assets/portfolio.js")
            self.assertNotIn("wixui", result)

    def test_local_video_and_original_vimeo_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Assets(Path(directory))
            raw = """<html><body><main><h1>Film</h1>
            <wow-video data-video-info='{"autoplay": true}'>
            <a href="https://video.wixstatic.com/video/x/file.mp4">download</a><video muted></video>
            </wow-video>
            <wix-iframe><iframe srcdoc='https://player.vimeo.com/video/123 https://player.vimeo.com/video/123?h=abc123'></iframe></wix-iframe>
            </main></body></html>"""
            with patch.object(assets, "remote", return_value="assets/media/video.mp4") as download:
                result = clean_html(raw, Path("index.html"), assets)
            download.assert_called_once()
            soup = BeautifulSoup(result, "html.parser")
            self.assertEqual(soup.video["src"], "assets/media/video.mp4")
            self.assertTrue(soup.video.has_attr("controls"))
            self.assertTrue(soup.video.has_attr("autoplay"))
            self.assertEqual(soup.iframe["src"], "https://player.vimeo.com/video/123?h=abc123")
            self.assertFalse(PROVIDER.search(result))

    def test_failed_unknown_source_link(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "Unmapped source link"):
                clean_html('<html><body><a href="https://example.wixsite.com/new">New</a></body></html>',
                           Path("index.html"), Assets(Path(directory)))

    def test_tree_can_be_cleaned_twice_without_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "index.html").write_text("<html><head><title>Test</title></head><body><h1>Hej</h1></body></html>", encoding="utf-8")
            clean_tree(source, root / "first")
            clean_tree(root / "first", root / "second")
            soup = BeautifulSoup((root / "second/index.html").read_text(encoding="utf-8"), "html.parser")
            self.assertEqual(len(soup.find_all("script")), 1)
            self.assertEqual(len(soup.select("#portfolio-standalone-style")), 1)
            self.assertEqual(soup.h1.get_text(), "Hej")


if __name__ == "__main__":
    unittest.main()
