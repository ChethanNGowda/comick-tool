import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fetch_characters import (
    fetch_animeplanet_html,
    fetch_anilist,
    fetch_fandom,
    main,
    parse_args,
    resolve_comick_title,
    title_matches,
)
from upload_characters import (
    accepted_reference,
    character_payload,
    matching_attributes,
    parse_characters,
    select_characters,
)


class TitleMatchingTests(unittest.TestCase):
    def test_image_download_default_depends_on_source(self):
        with patch("fetch_characters.sys.argv", ["fetch_characters.py", "--source", "animeplanet-html"]):
            self.assertFalse(parse_args().images)
        with patch("fetch_characters.sys.argv", ["fetch_characters.py", "--source", "animeplanet-html", "--images"]):
            self.assertTrue(parse_args().images)
        with patch("fetch_characters.sys.argv", ["fetch_characters.py", "--source", "anilist"]):
            self.assertTrue(parse_args().images)

    def test_title_matching_rejects_unrelated_results(self):
        self.assertFalse(title_matches("The Dragon Girlfriend Has Returned", "Blue Lotus"))
        self.assertTrue(title_matches("The Dragon Girlfriend Has Returned", "The Dragon Girlfriend Has Returned"))

    def test_anilist_keyword_search_rejects_unrelated_manga(self):
        response = {
            "data": {
                "Media": {
                    "id": 4,
                    "title": {"romaji": "Blue Lotus", "english": "Blue Lotus", "native": ""},
                    "characters": {"pageInfo": {"hasNextPage": False}, "nodes": []},
                }
            }
        }
        with patch("fetch_characters.http_json", return_value=response):
            with self.assertRaisesRegex(ValueError, "No AniList manga title matched"):
                fetch_anilist("The Dragon Girlfriend Has Returned")

    def test_explicit_anilist_url_accepts_org_domain(self):
        response = {
            "data": {
                "Media": {
                    "id": 30013,
                    "title": {"romaji": "One Piece", "english": "One Piece", "native": "ONE PIECE"},
                    "characters": {
                        "pageInfo": {"hasNextPage": False},
                        "nodes": [{
                            "id": 7,
                            "name": {"full": "Monkey D. Luffy", "native": "モンキー・D・ルフィ"},
                            "image": {"large": "https://img.example/luffy.jpg"},
                            "siteUrl": "https://anilist.co/character/7",
                        }],
                    },
                }
            }
        }
        with patch("fetch_characters.http_json", return_value=response):
            title, source, characters = fetch_anilist("https://anilist.org/manga/30013/One-Piece")
        self.assertEqual(title, "One Piece")
        self.assertEqual(source, "AniList manga 30013")
        self.assertEqual(characters[0]["name"], "Monkey D. Luffy")

    def test_saved_animeplanet_html_parses_titles_roles_and_portraits(self):
        page = """<!doctype html>
        <html><head><title>One Piece Characters</title></head><body>
        <link rel="canonical" href="https://www.anime-planet.com/manga/one-piece/characters" />
        <h1>One Piece - Characters</h1>
        <h2 class="aka">Alt title: ワンピース</h2>
        <h3 class="sub">Main Characters</h3>
        <table><tr><td><a href="/characters/monkey-d-luffy">
          <img alt="Monkey D. Luffy" src="https://cdn.anime-planet.com/characters/luffy.jpg" />
        </a></td><td><a href="/characters/monkey-d-luffy" class="name">Monkey D. Luffy</a></td></tr></table>
        <h3 class="sub">Secondary Characters</h3>
        <table><tr><td><a href="/characters/nami"><img alt="Nami" src="/characters/nami.jpg" /></a></td>
          <td><a href="/characters/nami" class="name">Nami</a>
          <div class="tags"><h4>Tags</h4><ul><li><a href="/characters/tags/orange-hair">Orange hair</a></li></ul></div></td></tr></table>
        </body></html>
        """
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.html"
            path.write_text(page, encoding="utf-8")
            title, source, characters = fetch_animeplanet_html(path)
        self.assertEqual(title, "One Piece")
        self.assertEqual(source, "Anime-Planet HTML one-piece")
        self.assertEqual(characters[0]["name"], "Monkey D. Luffy")
        self.assertEqual(characters[0]["role"], "main")
        self.assertEqual(characters[0]["image_url"], "https://cdn.anime-planet.com/characters/luffy.jpg")
        self.assertEqual(characters[0]["source"], "https://www.anime-planet.com/characters/monkey-d-luffy")
        self.assertEqual(characters[1]["role"], "supporting")
        self.assertEqual(characters[1]["image_url"], "https://www.anime-planet.com/characters/nami.jpg")
        self.assertEqual(characters[1]["tags"], ["Orange hair"])
        self.assertEqual(characters[1]["source"], "https://www.anime-planet.com/characters/nami")

    def test_animeplanet_normalizes_all_caps_surnames(self):
        page = """<!doctype html><html><body>
        <h1>Test - Characters</h1>
        <h3 class="sub">Secondary Characters</h3>
        <table>
          <tr><td><a href="/characters/aiyla-triss" class="name">Aiyla TRISS</a></td></tr>
          <tr><td><a href="/characters/charles-ii" class="name">Charles RAVENPOR II</a></td></tr>
        </table>
        </body></html>"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.html"
            path.write_text(page, encoding="utf-8")
            _, _, characters = fetch_animeplanet_html(path)
        self.assertEqual([c["name"] for c in characters], ["Aiyla Triss", "Charles Ravenpor II"])

    def test_fandom_category_fetches_characters_and_portraits(self):
        payload = {
            "query": {
                "general": {"sitename": "The Knight Who Only Lives Today Wiki"},
                "pages": {
                    "10": {
                        "pageid": 10,
                        "title": "Encrid",
                        "fullurl": "https://example.fandom.com/wiki/Encrid",
                        "original": {"source": "https://static.wikia.nocookie.net/img/encrid.jpg"},
                    },
                    "11": {
                        "pageid": 11,
                        "title": "Aizen",
                        "fullurl": "https://example.fandom.com/wiki/Aizen",
                    },
                },
            }
        }
        with patch("fetch_characters.http_json", return_value=payload):
            series, source, chars = fetch_fandom("https://example.fandom.com/wiki/Category:Characters")
        self.assertEqual(series, "The Knight Who Only Lives Today")
        self.assertEqual(source, "Fandom example.fandom.com")
        self.assertEqual([c["name"] for c in chars], ["Aizen", "Encrid"])
        self.assertEqual(chars[1]["image_url"], "https://static.wikia.nocookie.net/img/encrid.jpg")

    def test_fandom_infobox_extracts_tags_and_native_name(self):
        payload = {
            "query": {
                "general": {"sitename": "The Knight Who Only Lives Today Wiki"},
                "pages": {
                    "1": {
                        "pageid": 1,
                        "title": "Aisia",
                        "fullurl": "https://example.fandom.com/wiki/Aisia",
                        "revisions": [{
                            "slots": {
                                "main": {
                                    "*": "{{Character|status=Alive|species=Human|gender=Female|hair=Orange|affiliation=[[Knights of the Red Cloak]]|occupation=Junior Knight|hangul=에이시아}}"
                                }
                            }
                        }],
                    }
                },
            }
        }
        with patch("fetch_characters.http_json", return_value=payload):
            _, _, chars = fetch_fandom("https://example.fandom.com/wiki/Category:Characters")
        self.assertEqual(chars[0]["native"], "에이시아")
        self.assertEqual(
            chars[0]["tags"],
            ["Knights of the Red Cloak", "Junior Knight", "Human", "Female", "Orange"],
        )


class ComicKResolutionTests(unittest.TestCase):
    def test_saved_animeplanet_html_import_runs_before_anilist_when_selected(self):
        with tempfile.TemporaryDirectory() as folder:
            source_file = Path(folder) / "source.html"
            source_file.write_text("<html></html>", encoding="utf-8")
            args = argparse.Namespace(
                title="Dungeon eul Geurineun Hwaga",
                source="animeplanet-html",
                source_query="",
                source_file=source_file,
                images=False,
                output=Path(folder) / "characters.txt",
            )
            comic = {"id": "165854", "title": "Dungeon eul Geurineun Hwaga", "media_type": "manga"}
            chars = [{"name": "Hero", "native": "", "role": "main", "image_url": "", "source": ""}]
            with (
                patch("fetch_characters.require_terms"),
                patch("fetch_characters.comick_settings", return_value={}),
                patch("fetch_characters.connect", return_value=object()),
                patch("fetch_characters.resolve_comick_title", return_value=("dungeon-eul-geurineun-hwaga", comic)),
                patch(
                    "fetch_characters.fetch_animeplanet_html",
                    return_value=("The Painter Who Draws Dungeons", "Anime-Planet HTML the-painter-who-draws-dungeons", chars)
                ) as animeplanet_html,
                patch(
                    "fetch_characters.fetch_anilist",
                    side_effect=AssertionError("AniList should not run after local HTML succeeds")
                ) as anilist,
                patch("fetch_characters.parse_args", return_value=args),
            ):
                self.assertEqual(main(), 0)
            animeplanet_html.assert_called_once_with(source_file)
            anilist.assert_not_called()
            saved = json.loads(Path(folder, "characters.txt").with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(saved["source"], "Anime-Planet HTML the-painter-who-draws-dungeons")

    def test_main_accepts_pasted_comick_and_anilist_urls_as_one_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(
                title=(
                    "https://comick.dev/comic/02-one-piece\n"
                    "https://anilist.co/manga/30013/One-Piece"
                ),
                source="anilist",
                source_query="",
                images=False,
                output=Path(folder) / "characters.txt",
            )
            comic = {"id": "12345", "title": "One Piece", "media_type": "manga"}
            chars = [{"name": "Luffy", "native": "", "role": "main", "image_url": "", "source": ""}]
            with (
                patch("fetch_characters.require_terms"),
                patch("fetch_characters.comick_settings", return_value={}),
                patch("fetch_characters.connect", return_value=object()),
                patch("fetch_characters.resolve_comick_title", return_value=("02-one-piece", comic)) as resolve,
                patch("fetch_characters.fetch_anilist", return_value=("One Piece", "AniList manga 30013", chars)) as anilist,
                patch("fetch_characters.parse_args", return_value=args),
            ):
                self.assertEqual(main(), 0)
            resolve.assert_called_once()
            self.assertEqual(resolve.call_args.args[1], "https://comick.dev/comic/02-one-piece")
            anilist.assert_called_once_with("https://anilist.co/manga/30013/One-Piece")

    def test_anime_comick_link_is_rejected(self):
        api = Mock()
        with patch("fetch_characters.comic_details") as details:
            with self.assertRaisesRegex(ValueError, "Anime titles are not supported"):
                resolve_comick_title(api, "https://comick.dev/anime/02-one-piece")
        details.assert_not_called()

    def test_missing_title_does_not_resolve_from_unrelated_result(self):
        api = Mock()
        api.request.return_value = [{"slug": "blue-lotus", "title": "Blue Lotus"}]
        with self.assertRaisesRegex(ValueError, "No ComicK title matched"):
            resolve_comick_title(api, "The Dragon Girlfriend Has Returned")

    def test_anilist_source_does_not_fall_back_to_animeplanet(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(
                title="One Piece",
                source="anilist",
                source_query="",
                images=False,
                output=Path(folder) / "characters.txt",
            )
            comic = {"id": "12345", "title": "One Piece", "media_type": "manga"}
            chars = [{"name": "Luffy", "native": "", "role": "main", "image_url": "", "source": ""}]
            with (
                patch("fetch_characters.require_terms"),
                patch("fetch_characters.comick_settings", return_value={}),
                patch("fetch_characters.connect", return_value=object()),
                patch("fetch_characters.resolve_comick_title", return_value=("02-one-piece", comic)),
                patch("fetch_characters.fetch_anilist", return_value=("One Piece", "AniList manga 1", chars)) as anilist,
                patch("fetch_characters.fetch_animeplanet_html") as animeplanet_html,
                patch("fetch_characters.parse_args", return_value=args),
            ):
                self.assertEqual(main(), 0)
            anilist.assert_called()
            animeplanet_html.assert_not_called()


class UploadPayloadTests(unittest.TestCase):
    def test_character_filter_selects_one_exact_name_case_insensitively(self):
        characters = [{"name": "Anna"}, {"name": "Annabelle"}, {"name": "Zayar"}]
        self.assertEqual(select_characters(characters, " anna "), [characters[0]])

    def test_character_filter_rejects_missing_ambiguous_or_limited_selection(self):
        characters = [{"name": "Anna"}, {"name": "anna"}]
        with self.assertRaisesRegex(ValueError, "No character named"):
            select_characters(characters, "Nina")
        with self.assertRaisesRegex(ValueError, "More than one"):
            select_characters(characters, "Anna")
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            select_characters(characters, "Anna", "1")
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            select_characters(characters, "", "1", "2")

    def test_character_filter_selects_by_number(self):
        characters = [{"name": "Arthur"}, {"name": "Sylvie"}, {"name": "Grawder"}]
        self.assertEqual(select_characters(characters, number="2"), [characters[1]])
        self.assertEqual(select_characters(characters, number="#3, 1, 3"), [characters[2], characters[0]])
        with self.assertRaisesRegex(ValueError, "does not exist"):
            select_characters(characters, number="4")
        with self.assertRaisesRegex(ValueError, "Invalid character number"):
            select_characters(characters, number="abc")

    def test_character_payload_matches_comick_cast_request(self):
        character = {
            "name": "Monkey D. Luffy",
            "native_name": "モンキー・D・ルフィ",
            "role": "main",
            "description": "Main character",
        }
        self.assertEqual(
            character_payload(
                character,
                12345,
                image_url="https://img.example/luffy.jpg",
                source="AniList manga 30013",
                source_url="https://anilist.co/character/7",
            ),
            {
                "kind": "character",
                "operation": "cast",
                "proposal": {
                    "action": "new",
                    "comicId": 12345,
                    "name": "Monkey D. Luffy",
                    "nativeName": "モンキー・D・ルフィ",
                    "aliases": [],
                    "biography": "",
                    "role": "Main",
                    "image": "https://img.example/luffy.jpg",
                },
                "explanation": "Imported from AniList manga 30013.",
                "sourceUrl": "https://anilist.co/character/7",
            },
        )

    def test_character_text_parsing(self):
        characters = parse_characters(
            "Character 1: (main)\nName: Monkey D. Luffy\n"
            "Other: モンキー・D・ルフィ\nDescription: Main character\nTags: Pirate, Straw Hat\n"
            "Portrait: https://img.example/luffy.jpg\nSource: https://anilist.co/character/7\n"
        )
        self.assertEqual(characters[0]["role"], "main")
        self.assertEqual(characters[0]["name"], "Monkey D. Luffy")
        self.assertEqual(characters[0]["native_name"], "モンキー・D・ルフィ")
        self.assertEqual(characters[0]["tags"], ["Pirate", "Straw Hat"])
        self.assertEqual(characters[0]["source"], "https://anilist.co/character/7")

    def test_local_portrait_is_sent_as_portrait_upload(self):
        payload = character_payload(
            {"name": "Jemina", "role": "supporting", "description": "Supporting character"},
            95329,
            portrait_upload="https://uploads.example/portrait.webp",
        )
        self.assertEqual(payload["proposal"]["portraitUpload"], "https://uploads.example/portrait.webp")
        self.assertNotIn("image", payload["proposal"])
        self.assertEqual(payload["proposal"]["biography"], "")

    def test_source_tags_map_only_to_available_comick_attributes(self):
        options = [
            {"slug": "villain", "label": "Villain"},
            {"slug": "hero", "label": "Hero"},
        ]
        attributes = matching_attributes(["Villain", "Freckles", "villain"], options)
        payload = character_payload(
            {
                "name": "Jemina",
                "role": "supporting",
                "description": "A lively character",
                "tags": ["Villain", "Freckles", "villain"],
            },
            "95329",
            attributes=attributes,
            source="Anime-Planet HTML sample",
        )
        self.assertEqual(payload["proposal"]["attributes"], ["villain"])
        self.assertEqual(payload["proposal"]["aliases"], ["Villain", "Freckles", "villain"])
        self.assertEqual(payload["proposal"]["biography"], "A lively character")
        self.assertEqual(
            payload["explanation"],
            "Imported from Anime-Planet HTML sample.",
        )

    def test_accepted_reference_is_reported(self):
        self.assertEqual(
            accepted_reference({"data": {"request": {"id": 321, "status": "pending"}}}),
            "321",
        )


if __name__ == "__main__":
    unittest.main()
