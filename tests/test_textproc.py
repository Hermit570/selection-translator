import random
import unittest

from selection_translator.textproc import normalize, split_text, translate_in_chunks


class Wraps(unittest.TestCase):
    def test_wrapped_lines_become_one_line(self):
        for eol in ("\n", "\r\n", "\r"):
            text = eol.join(["The quick brown fox jumps over the lazy",
                             "dog and then runs back to the forest",
                             "before night falls."])
            self.assertEqual(normalize(text),
                             "The quick brown fox jumps over the lazy dog and then runs "
                             "back to the forest before night falls.")

    def test_wrap_where_a_sentence_ends_at_the_margin(self):
        self.assertEqual(normalize("This sentence is as wide as the column.\nAnother one starts right here and goes\non."),
                         "This sentence is as wide as the column. Another one starts right here and goes on.")

    def test_hyphenated_word(self):
        self.assertEqual(normalize("We study the inter-\r\nnational trade of goods."),
                         "We study the international trade of goods.")
        self.assertEqual(normalize("We study the trans\u00ad\nlation of text."), "We study the translation of text.")
        self.assertEqual(normalize("A soft\u00adware tool"), "A software tool")

    def test_real_hyphens_survive(self):
        self.assertEqual(normalize("This is a well-\nknown result."), "This is a well-known result.")
        self.assertEqual(normalize("The effects of COVID-\n19 on travel."), "The effects of COVID-19 on travel.")
        self.assertEqual(normalize("A state-of-\nthe-art system."), "A state-of-the-art system.")
        self.assertEqual(normalize("A data-driven plan. We like data-\ndriven plans."),
                         "A data-driven plan. We like data-driven plans.")
        self.assertEqual(normalize("- first thing\n- second thing"), "- first thing\n- second thing")

    def test_cjk_joined_without_spaces(self):
        self.assertEqual(normalize("機器翻譯是利用電腦將一種自然語言轉換\n為另一種自然語言的過程，它是計算語言\r\n學的分支。"),
                         "機器翻譯是利用電腦將一種自然語言轉換為另一種自然語言的過程，它是計算語言學的分支。")
        self.assertEqual(normalize("これは日本語の文章で、行の途中で折り返\nされています。"),
                         "これは日本語の文章で、行の途中で折り返されています。")

    def test_korean_keeps_word_space(self):
        self.assertEqual(normalize("이 문장은 여러 줄로 나뉘어 있는\n한국어 문장입니다."),
                         "이 문장은 여러 줄로 나뉘어 있는 한국어 문장입니다.")


class Structure(unittest.TestCase):
    def test_paragraphs(self):
        self.assertEqual(normalize("The first paragraph is wrapped over\ntwo lines.\r\n \r\n\r\nThe second one."),
                         "The first paragraph is wrapped over two lines.\n\nThe second one.")

    def test_heading_is_not_glued_to_body(self):
        self.assertEqual(normalize("Introduction\nMachine translation has a long history that\nstarted in the 1950s."),
                         "Introduction\nMachine translation has a long history that started in the 1950s.")

    def test_lists_with_wrapped_items(self):
        self.assertEqual(
            normalize("Things to do before the meeting starts:\n"
                      "\u2022 Prepare the slides and send them to the\n  whole team\n"
                      "\u2022 Book a room\n1. One\n2) Two\n(3) Three\nThanks"),
            "Things to do before the meeting starts:\n"
            "\u2022 Prepare the slides and send them to the whole team\n"
            "\u2022 Book a room\n1. One\n2) Two\n(3) Three\nThanks")
        self.assertEqual(normalize("a. red\nb. blue"), "a. red\nb. blue")

    def test_cjk_lists(self):
        text = "會議之前需要完成以下所有的準備事項：\n一、準備投影片\n二、預約會議室\n（三）寄出通知\n1、確認名單"
        self.assertEqual(normalize(text), text)

    def test_initial_is_not_a_list(self):
        self.assertEqual(normalize("The experiment was first described by\nJ. Smith in his thesis."),
                         "The experiment was first described by J. Smith in his thesis.")

    def test_short_lines_and_tables_stay(self):
        for text in ("apple\nbanana\ncherry", "Name\tAge\nAnn\t30\nBob\t41"):
            self.assertEqual(normalize(text), text)

    def test_blank(self):
        self.assertEqual(normalize(" \r\n\t\r\n"), "")

    def test_no_word_is_ever_lost(self):
        rng = random.Random(1)
        words = ["alpha", "Beta", "42", "-", "\u2022", "中文", "。", "end.", "1.", "a.", "x\ty", "\u3000"]
        for _ in range(3000):
            text = "".join(rng.choice(words) + rng.choice([" ", "\n", "\r\n", "\n\n", ""]) for _ in range(25))
            # Only a hyphen at a line break may disappear.
            strip = lambda t: "".join(t.replace("-", "").split())
            self.assertEqual(strip(normalize(text)), strip(text))


class LongText(unittest.TestCase):
    def test_split_is_lossless_and_within_limit(self):
        samples = ["Sentence one is here. " * 400, "這是一個很長的句子。" * 300, "x" * 5000,
                   "para one.\n\npara two\n- item\n" * 200, "\U0001f600" * 700]
        for text in samples:
            for limit in (50, 997):
                for measure in (len, lambda t: len(t.encode())):
                    chunks = split_text(text, limit, measure)
                    self.assertEqual("".join(chunks), text)
                    self.assertTrue(all(0 < measure(c) <= limit for c in chunks))

    def test_prefers_paragraph_boundary(self):
        self.assertEqual(split_text("a" * 30 + "\n\n" + "b" * 30, 40), ["a" * 30 + "\n\n", "b" * 30])

    def test_separators_survive_an_engine_that_strips(self):
        text = "\n\n".join(f"Paragraph {i} has some words." for i in range(100))
        seen = []
        result = translate_in_chunks(text, 200, lambda t: t.upper(), progress=lambda i, n: seen.append((i, n)))
        self.assertEqual(result, text.upper())
        self.assertEqual(seen[-1][0], seen[-1][1])
        self.assertGreater(len(seen), 5)
