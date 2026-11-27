"""The public reader experience: a human name comes before a machine identifier, the first screen says what this is, why it
matters and what to do next, one path leads in, and the reference surfaces keep the identifiers that make them quick to look up."""
import html
import json
import re
import sys
import unittest

import support  # noqa: F401  (puts scripts/ on the path)

REPO = support.REPO
FIGURES = REPO / "figures"
sys.path.insert(0, str(FIGURES / "src"))

import svg_figures  # noqa: E402  (the banner's lift)

#: The abstract labels of the schema's examples and the evaluation fixtures, and the identifiers of a contract, a test and a group.
ABSTRACT_LABEL = re.compile(r"\b(?:S0[12]|D01|V01|P01)\b|\bM0[12]/v\d\b")
MACHINE_ID = re.compile(r"\b(?:C0[1-7]|EV\d\d|DP\d{3}|AUTH\d{3}|G0\d)\b")
ID_FIRST_LABEL = re.compile(r"^(?:C0[1-7]|G0\d|EV\d\d|S0\d|M0\d|P01|V01|D01)(?:/v\d)?\b")
ID_FIRST_LINK = re.compile(r"\[(?:C0[1-7]|EV\d\d|G0\d)\s+[A-Za-z]")
CLAIM = "This is a reference architecture, not a production deployment or benefit claim. The contracts and synthetic examples are tested; real-world effectiveness has not been evaluated."


def text(relative):
    return (REPO / relative).read_text(encoding="utf-8")


def pages(*patterns):
    found = []
    for pattern in patterns:
        found += sorted(path.relative_to(REPO).as_posix() for path in REPO.glob(pattern))
    return found


def without_generated_blocks(markdown):
    return re.sub(r"<!-- (figure:\w+|banner):start -->.*?<!-- \1:end -->", "", markdown, flags=re.S)


def svg_words(name):
    svg = (FIGURES / name).read_text(encoding="utf-8")
    return [html.unescape(node) for node in re.findall(r"<text\b[^>]*>(.*?)</text>", svg, flags=re.S)]


def first_screen():
    """What a reader sees before the first section heading, without the banner."""
    body = without_generated_blocks(text("README.md"))
    return body.split("\n## ", 1)[0]


class TheFirstScreen(unittest.TestCase):
    def test_it_says_what_this_is_why_it_matters_and_what_to_do_next(self):
        screen = first_screen()
        self.assertTrue(screen.startswith("\n# Evidence at Human Scale") or screen.lstrip().startswith("# Evidence at Human Scale"))
        self.assertIn("Reference architecture for accountable decisions in agentic systems", screen)
        self.assertIn("cannot easily tell what is a source record, what is a model's inference and what is missing", screen, "the practical problem")
        self.assertIn("one decision packet that keeps them apart", screen, "the architecture's response")
        self.assertIn("[Start with the ten-minute path](#ten-minute-path)", screen, "the next action")

    def test_it_holds_no_version_code_identifier_or_process_language(self):
        screen = first_screen()
        self.assertEqual(re.findall(r"\bv?\d+\.\d+\.\d+\b", screen), [])
        self.assertEqual(MACHINE_ID.findall(screen) + ABSTRACT_LABEL.findall(screen), [])
        for word in ("candidate", "changelog", "release notes", "pull request", "disclaimer"):
            self.assertNotIn(word, screen.lower())

    def test_it_repeats_no_status_block_and_offers_one_path(self):
        screen = first_screen()
        self.assertNotIn("not a production deployment", screen)
        self.assertEqual(screen.count("](#"), 1, "one way in, not several")

    def test_the_banner_follows_the_opening_text_and_leads_into_the_path(self):
        """The drawing carries its own title and subtitle, so it follows the title, the subtitle and the opening paragraph and is not read as a
        second title under the first. The path starts directly after it. The drawing and its generated block are unchanged."""
        readme = text("README.md")
        self.assertTrue(readme.startswith("# Evidence at Human Scale\n\n**Reference architecture for accountable decisions in agentic systems**\n\nWhen several systems"))
        self.assertRegex(readme, r"\[Start with the ten-minute path\]\(#ten-minute-path\)\.\*\*\n\n<!-- banner:start -->\n")
        self.assertRegex(readme, r"<!-- banner:end -->\n\n## Ten-minute path\n")
        self.assertEqual(readme.count("<!-- banner:start -->"), 1)
        self.assertEqual(readme.count("<picture>"), 1)
        self.assertEqual(readme.count("<img "), 1)
        self.assertLess(readme.index("## Ten-minute path"), readme.index("## 1. The problem, in one invoice"))
        self.assertEqual(re.findall(r"\[\s*\]\(\s*\)", readme), [], "no empty-link editing artifacts")

    def test_there_is_one_title_and_nothing_after_the_path_restarts_the_page_with_a_picture(self):
        readme = text("README.md")
        self.assertEqual(re.findall(r"(?m)^# ", re.sub(r"(?s)```.*?```", "", readme)), ["# "], "one document title")
        self.assertEqual(re.findall(r"(?i)<h1\b", readme), [], "no second title written as HTML")
        after_the_path = readme.split("\n## Quickstart", 1)[1]
        for marker in ("<picture", "<img ", "<!-- banner:", "!["):
            self.assertNotIn(marker, after_the_path, marker)

    def test_go_deeper_is_a_short_transition_followed_directly_by_the_navigation(self):
        readme = text("README.md")
        self.assertLess(readme.index("## Quickstart"), readme.index("## Go deeper"))
        deeper = readme.split("\n## Go deeper\n", 1)[1].split("\n## ", 1)[0]
        self.assertTrue(deeper.startswith("\nThe five-step path is complete. From here, choose the level of detail you need.\n\n| Goal | Where |\n"), deeper[:160])
        self.assertNotIn("Everything below is optional", readme)

    def test_the_one_path_has_five_numbered_steps_and_the_quickstart_comes_after_it(self):
        readme = text("README.md")
        self.assertEqual(readme.count("## Ten-minute path"), 1)
        self.assertEqual(readme.count("## Quickstart"), 1)
        self.assertLess(readme.index("## Ten-minute path"), readme.index("## Quickstart"))
        path = readme.split("## Ten-minute path", 1)[1].split("\n## Quickstart", 1)[0]
        headings = re.findall(r"(?m)^## (.+)$", path)
        self.assertEqual([int(re.match(r"(\d+)\. ", heading).group(1)) for heading in headings if re.match(r"\d+\. ", heading)], [1, 2, 3, 4, 5], "no number missing, repeated or out of order")
        self.assertEqual([heading for heading in headings if not re.match(r"\d+\. ", heading)], [], "every step of the path is numbered")
        self.assertNotRegex(path, r"(?m)^\d+\. ", "the steps are the numbered headings; a numbered list inside a step would read as a second sequence")

    def test_the_path_ends_with_a_conclusion_and_one_next_step_and_not_with_an_index(self):
        path = text("README.md").split("## Ten-minute path", 1)[1].split("\n## Quickstart", 1)[0]
        last = path.split("\n## 5. ", 1)[1]
        closing = last.split("\n### Where the path ends", 1)[1]
        blocks = closing.strip().split("\n\n")
        self.assertLessEqual(len(blocks), 2, "a conclusion, not five symmetrical recap blocks")
        self.assertNotRegex(closing, r"(?m)^- \*\*")
        for phrase in ("evidence types", "Decision Owner", "approval", "execution", "seven contracts", "Each domain supplies",
                       "JSON Schema bundle", "validators", "reference commit check", "one invented example",
                       "gateway remains a reference pattern", "reference projection", "not an authorization service",
                       "#what-this-shows-and-what-it-does-not"):
            self.assertIn(phrase, closing)
        self.assertIn("(docs/implementation-guide.md)", last, "working templates remain reachable from step 5")
        self.assertTrue(closing.rstrip().endswith("pick one recurring decision and replay one recent case on paper with its Decision Owner."))
        for index in ("docs/paper/README.md", "architecture/README.md", "figures/README.md", "contracts/README.md", "docs/README.md"):
            self.assertNotIn("(%s" % index, closing, "the last step does not end at an index: " + index)

    def test_the_problem_keeps_its_anchor_and_names_its_things_before_their_numbers(self):
        problem = text("README.md").split("## 1. The problem, in one invoice", 1)[1].split("\n## ", 1)[0]
        for phrase in ("invoice", "goods receipt", "100 units, EUR 18,400", "60 units", "two AI assistants",
                       "AI summaries", "same receipt", "independent corroboration", "treasury service",
                       "requestor's read permissions", "controller still owns the decision"):
            self.assertIn(phrase, problem)
        for spoiler in ("second pallet", "corrected", "corrects", "non-current", "stops being current", "approving again"):
            self.assertNotIn(spoiler, problem)
        self.assertEqual(MACHINE_ID.findall(problem) + re.findall(r"\bINV-\d|GR-\d", problem), [])

    def test_the_evidence_types_are_grounded_in_the_invoice_before_their_limits(self):
        answer = text("README.md").split("## 2. ", 1)[1].split("\n## ", 1)[0]
        for example in ("warehouse receipt says 60 units", "three-way-match rule finds that invoice and receipt do not match",
                        "AI summary suggests a receiving delay"):
            self.assertLess(answer.index(example), answer.index("what each establishes"))
        for distinction in ("what its source asserted", "what the declared rule produced from stated inputs",
                            "not that the interpretation is true", "approval and execution remain separate steps"):
            self.assertIn(distinction, answer)

    def test_the_packet_table_keeps_counts_and_material_qualifications_visible(self):
        review = text("README.md").split("## 3. ", 1)[1].split("\n## ", 1)[0]
        for category in ("Supported claims", "Labeled inferences", "Conflicts and gaps", "Recommendations", "Action proposals"):
            self.assertIn("| " + category + " |", review)
        for phrase in ("invoice says 100 units", "receipt says 60", "seven supported claims", "exact record version",
                       "two AI summaries", "same underlying receipt", "two independent corroborations", "labeled model inferences",
                       "cause is not established", "Seven labeled gaps", "treasury service that did not answer",
                       "out-of-date screening", "requestor may not read", "proposed and not executed",
                       "does not authorize", "usability is an open evaluation question", "mechanical",
                       "does not read free text for meaning", "does not show that a claim means what its source means"):
            self.assertIn(phrase, review)

    def test_the_correction_precedes_commit_and_all_four_reasons_remain_explicit(self):
        action = text("README.md").split("## 4. ", 1)[1].split("\n## ", 1)[0]
        events = ("10:35", "10:40", "second pallet", "13:40", "from 60 to 100", "13:45", "approval was revoked",
                  "14:10", "new proposal needed a new approval", "When the 16:00 payment run", "refused it at commit")
        positions = [action.index(event) for event in events]
        self.assertEqual(positions, sorted(positions))
        for reason in ("four independent reasons", "approval had been revoked", "evidence the proposal cites had been superseded",
                       "56 hours old against a 24-hour policy",
                       "precondition failed because the proposal cites neither a current passing match result nor a current fresh screening"):
            self.assertIn(reason, action)
        for boundary in ("gateway submitted nothing", "does not prove that nobody else changed the target",
                         "separate authoritative target check after the attempt", "this attempt, target and scope",
                         "small stateless reference function, not a production gateway",
                         "does not show that a real system would notice the correction in time",
                         "or that blocking is the right business outcome"):
            self.assertIn(boundary, action)
        self.assertNotIn("not_executed_verified", action, "the state machine belongs to optional depth")

    def test_monday_starts_with_one_case_and_keeps_the_programme_optional(self):
        monday = text("README.md").split("## 5. What to do on Monday", 1)[1].split("\n### Where the path ends", 1)[0]
        self.assertTrue(monday.lstrip().startswith("Pick one recurring, consequential decision and replay one recent case on paper with its Decision Owner"))
        for item in ("decision question", "evidence actually used", "missing or inaccessible", "actions that could follow",
                     "who may read, who may approve and who may execute", "approval and execution boundaries",
                     "(docs/paper/14-start-monday.md)", "(docs/implementation-guide.md)", "optional next steps"):
            self.assertIn(item, monday)
        self.assertNotRegex(monday, r"(?m)^(?:- |\d+\. )", "the implementation programme stays in the linked guide")

    def test_the_version_and_date_are_given_where_a_citation_needs_them(self):
        from eahs import __version__
        cite = text("README.md").split("## Citing, contributing, security", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`v%s`" % __version__, cite)


class TheBanner(unittest.TestCase):
    NAMES = [("banner-light.svg"), ("banner-dark.svg"), ("banner-wide-light.svg"), ("banner-wide-dark.svg")]
    CONCEPTS = ("Evidence stays distinct", "Goods receipt", "source record", "Three-way match", "deterministic finding", "AI explanation", "model inference",
                "One decision packet", "Claims", "cite evidence", "Inferences", "remain labeled", "Conflicts and gaps", "stay visible", "Proposals", "are not actions",
                "A person decides", "Approve", "Hold")

    def test_it_explains_in_human_words_and_is_understood_without_an_identifier(self):
        for name in self.NAMES:
            words = " | ".join(svg_words(name))
            for concept in self.CONCEPTS:
                self.assertIn(concept, words, "%s: %s" % (name, concept))
            self.assertIn("Current evidence is rechecked", words)
            self.assertEqual(ABSTRACT_LABEL.findall(words) + MACHINE_ID.findall(words), [], name)
            self.assertNotRegex(words, r"(?i)ai-powered|trusted ai|microsoft|copilot")

    def test_the_concept_comes_before_the_kind_in_the_order_the_reader_meets_them(self):
        words = svg_words("banner-wide-light.svg")
        order = [words.index(w) for w in ("Evidence stays distinct", "One decision packet", "A person decides")]
        self.assertEqual(order, sorted(order))
        self.assertLess(words.index("Goods receipt"), words.index("source record"))

    def test_the_readme_alt_text_says_the_same_in_words(self):
        alt = re.search(r'<img src="figures/banner-light.svg" alt="([^"]+)"', text("README.md")).group(1)
        for concept in ("goods receipt", "three-way match", "AI explanation", "source record", "deterministic finding", "model inference", "claims cite evidence", "proposals are not actions"):
            self.assertIn(concept, alt)
        self.assertEqual(ABSTRACT_LABEL.findall(alt) + MACHINE_ID.findall(alt), [])

    def test_the_banner_alt_text_gives_the_decision_line_as_the_banner_does(self):
        meta = json.loads(text("figures/figures.json"))["banner"]["alt"]
        self.assertIn("A person decides: approve or hold. Current evidence is rechecked before action.", meta)
        self.assertNotIn("after rechecking", meta)

    def test_the_drawings_start_with_their_first_panel_and_repeat_neither_the_title_nor_the_subtitle(self):
        """The README gives the title and the subtitle directly above the banner, so the drawing must not say them again."""
        for name in self.NAMES:
            words = svg_words(name)
            self.assertEqual(words[0], "Evidence stays distinct", name)
            self.assertNotIn("Evidence at Human Scale", " | ".join(words), name)
            self.assertNotIn("Reference architecture", " | ".join(words), name)

    def test_the_alt_text_and_the_description_do_not_say_the_subtitle_again(self):
        subtitle = "Reference architecture for accountable decisions in agentic systems"
        self.assertIn(subtitle, first_screen(), "the subtitle is given once, in the text above the banner")
        readme_alt = re.search(r'<img src="figures/banner-light.svg" alt="([^"]+)"', text("README.md")).group(1)
        description = re.search(r"<desc id=\"d\">(.*?)</desc>", text("figures/banner-light.svg"), flags=re.S).group(1)
        for words in (readme_alt, description, json.loads(text("figures/figures.json"))["banner"]["alt"]):
            self.assertNotIn(subtitle, words)

    def test_a_drawing_keeps_extra_space_above_its_first_panel_so_that_it_sits_evenly_between_the_text_and_the_next_heading(self):
        """In the README a paragraph ends just above the picture and a heading starts just below it, and the heading's own top margin leaves more
        room below the picture than above it. Measured on GitHub, the lift that the drawings keep above their first panel makes the space
        above the picture and below it the same."""
        self.assertGreaterEqual(svg_figures.BANNER_LIFT, 15)
        for name in self.NAMES:
            svg = text("figures/" + name)
            height = float(re.search(r'viewBox="0 0 \d+ (\d+)"', svg).group(1))
            panels = [tuple(float(v) for v in match) for match in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', svg)]
            above, below = min(p[1] for p in panels), height - max(p[1] + p[3] for p in panels)
            self.assertAlmostEqual(above - below, svg_figures.BANNER_LIFT, delta=1.0, msg=(name, above, below))

    def test_no_drawing_leads_with_an_identifier_before_its_concept(self):
        for path in sorted(FIGURES.glob("*.svg")):
            for word in svg_words(path.name):
                self.assertNotRegex(word.strip(), ID_FIRST_LABEL, "%s: %r puts an identifier before its concept" % (path.name, word))


class HumanNamesBeforeIdentifiers(unittest.TestCase):
    PRIMARY = pages("README.md", "docs/paper/[0-9]*.md", "docs/implementation-guide.md", "architecture/README.md", "examples/*/README.md", "examples/README.md")

    def test_no_link_in_a_first_read_page_leads_with_an_identifier(self):
        found = [(page, hit) for page in self.PRIMARY for hit in ID_FIRST_LINK.findall(without_generated_blocks(text(page)))]
        self.assertEqual(found, [])

    def test_the_abstract_labels_do_not_reach_the_paper_the_readme_or_the_first_use_examples(self):
        found = []
        for page in pages("README.md", "docs/paper/*.md", "examples/0[1-9]-*/README.md", "examples/1*/README.md"):
            found += [(page, hit) for hit in ABSTRACT_LABEL.findall(text(page))]
        self.assertEqual(found, [])

    def test_a_figure_names_its_things_in_words_and_puts_an_identifier_after_them(self):
        with open(FIGURES / "figures.json", encoding="utf-8") as handle:
            figures = json.load(handle)["figures"]
        for figure in figures:
            for key in ("caption", "alt"):
                self.assertEqual(ABSTRACT_LABEL.findall(figure[key]), [], "%s %s" % (figure["id"], key))
                self.assertNotRegex(figure[key], r"\bG0\d\b", "%s %s: a group is named, not numbered" % (figure["id"], key))

    def test_the_receipt_states_are_named_in_words_before_their_values(self):
        for name in ("F06-light.svg", "F06-dark.svg"):
            words = svg_words(name)
            for human, value in (("Outcome unknown", "unknown \u00b7"), ("Partly verified", "partial \u00b7"), ("Completed and verified", "completed_verified"), ("Verified no effect", "not_executed_verified")):
                self.assertLess(words.index(human), next(i for i, w in enumerate(words) if w.startswith(value)), "%s: %s" % (name, human))
            self.assertEqual([w for w in words if w.strip() in ("unknown", "partial", "completed_verified", "not_executed_verified")], [], "%s: no card or chip is headed by a state value alone" % name)
        figure = next(f for f in json.loads(text("figures/figures.json"))["figures"] if f["id"] == "F06")
        self.assertLess(figure["alt"].index("Outcome unknown"), len(figure["alt"]))
        self.assertNotRegex(figure["alt"], r"completed_verified|not_executed_verified", "the alt text is in words")
        self.assertIn("completed_verified", figure["caption"], "the stable values stay in the caption, after the words")
        self.assertLess(figure["caption"].index("a verified no-effect"), figure["caption"].index("not_executed_verified"))

    def test_a_link_in_a_first_use_example_names_the_page_and_not_only_its_number(self):
        """"[05]" says nothing to a reader who has not met folder 05. A lookup row (its first cell is a code) may stay terse."""
        bare = re.compile(r"\[\d{2}\]\(")
        found = []
        for page in pages("examples/0[1-9]-*/README.md", "examples/1[0-2]-*/README.md"):
            found += [(page, line[:70]) for line in text(page).split("\n") if bare.search(line) and not line.startswith("| `")]
        self.assertEqual(found, [])

    def test_the_commit_figure_names_the_receipt_states_in_words(self):
        """F05 listed four state values and no words. The values belong to the receipt and to F06, where each comes after its name."""
        for name in ("F05-light.svg", "F05-dark.svg"):
            words = " ".join(svg_words(name)).lower()
            for human in ("completed and verified", "unknown", "partly verified", "verified no effect"):
                self.assertIn(human, words, "%s: %s" % (name, human))
            self.assertEqual(re.findall(r"completed_verified|not_executed_verified|\bpartial\b", words), [], name)
        figure = next(f for f in json.loads(text("figures/figures.json"))["figures"] if f["id"] == "F05")
        description = figure["description"]
        self.assertLess(description.index("completed and verified"), description.index("completed_verified"), "the words come before the values")
        self.assertLess(description.index("verified no effect"), description.index("not_executed_verified"))

    def test_the_late_correction_figure_says_that_the_packet_lists_the_proposal_and_the_delegation_holds_the_approval(self):
        figure = next(f for f in json.loads(text("figures/figures.json"))["figures"] if f["id"] == "F10")
        self.assertIn("the packet (C04) lists a proposal, and the delegation (C06) holds an approval of it", figure["description"])
        for name in ("F10-light.svg", "F10-dark.svg"):
            self.assertNotIn("Packet (C04) and delegation (C06)", svg_words(name), name)

    def test_the_two_summaries_have_one_name_on_the_reader_pages(self):
        """A reader meets them as AI summaries; the kind, model inference, is named beside it, not a third name for the same thing."""
        found = [page for page in self.PRIMARY if re.search(r"(?i)model summar", without_generated_blocks(text(page)))]
        self.assertEqual(found, [])

    def test_the_story_table_keeps_the_record_numbers_after_the_names(self):
        story = text("examples/README.md").split("## The story", 1)[1].split("## Folder map", 1)[0]
        self.assertIn("Goods receipt `GR-5521` v1", story)
        self.assertIn("Invoice `INV-2026-0417` arrives", story)

    def test_a_table_of_a_first_use_example_names_a_record_before_its_identifier(self):
        starts_with_an_identifier = re.compile(r"^(?:\|\s*|\s*(?:\d+\.|-)\s+)`[A-Z]{2,5}-[A-Z0-9-]+`")
        for page in pages("examples/0[1-9]-*/README.md", "examples/1[0-2]-*/README.md"):
            self.assertEqual([line[:70] for line in text(page).split("\n") if starts_with_an_identifier.match(line)], [], page)
        packet = text("examples/05-decision-packet/README.md")
        self.assertIn("Hold the invoice (`REC-0417-1`)", packet)
        self.assertLess(packet.index("Hold the invoice (`REC-0417-1`)"), packet.index("`REC-0417-1B`"))

    def test_the_abstract_labels_are_explained_where_the_reference_material_uses_them(self):
        page = text("examples/README.md").split("## Reading the abstract labels in the reference material", 1)[1]
        for label in ("`S01/v1`", "`S02/v1`", "`V01/v1`", "`P01`"):
            self.assertIn(label, page)
        self.assertLess(page.index("The goods receipt"), page.index("`S01/v1`"), "the story's name comes first in the table")


class OneVoiceOnTheStatus(unittest.TestCase):
    def test_the_full_standing_claim_is_at_the_entry_and_on_the_claims_page_only(self):
        found = [page for page in pages("*.md", "*/*.md", "*/*/*.md", "*/*/*/*.md") if CLAIM in text(page) and page != "CHANGELOG.md"]
        self.assertEqual(found, ["README.md", "docs/claims-and-limits.md"])

    def test_a_secondary_page_links_to_the_claims_page_instead_of_repeating_it(self):
        for page, anchor in (("architecture/README.md", "claims-and-limits.md#evidence-classes-kept-apart"), ("evaluation/README.md", "claims-and-limits.md"),
                             ("docs/paper/00-overview.md", "claims-and-limits.md")):
            self.assertIn(anchor, text(page), page)

    def test_a_limit_that_changes_what_a_page_means_stays_on_the_page(self):
        self.assertIn("not a production deployment", text("evaluation/README.md"))
        self.assertIn("real-world effectiveness has not been evaluated", text("docs/paper/00-overview.md"))
        self.assertIn("None of it has been run", text("evaluation/README.md"))

    def test_the_architecture_entry_and_the_examples_guide_say_it_once_and_link_the_rest(self):
        architecture = text("architecture/README.md")
        self.assertEqual(architecture.count("production deployment"), 1, "one status sentence, with its link")
        self.assertNotIn("no assurance about any deployment", architecture)
        section = text("examples/README.md").split("### What a pass means, and what it does not", 1)[1].split("\n## ", 1)[0]
        self.assertIn("(../docs/claims-and-limits.md)", section)
        self.assertLess(len(section.split("\n", 2)[2].strip()), 260, "one sentence and a link, not the statement again")


class DeepLinksOfEarlierReleasesKeepWorking(unittest.TestCase):
    """A page was reorganized for the reader, but a link to a section of v1.0.1 still lands on the section that replaced it."""

    def test_the_smallest_useful_experiment_lands_on_the_experiment_and_not_on_the_quickstart(self):
        """In v1.0.1 this was the exercise of replaying one case on paper. Today that exercise is the first step that closes the ten-minute path."""
        after = text("README.md").split('<a id="the-smallest-useful-experiment"></a>', 1)[1]
        heading = next(line for line in after.split("\n") if line.strip() and not line.startswith("<a id="))
        self.assertEqual(heading, "## 5. What to do on Monday")
        section = after.split("\n## ")[1]
        self.assertIn("replay one recent case on paper", section)
        self.assertNotIn("pip install", section)

    def test_the_examples_guide_links_the_claims_page_once(self):
        self.assertEqual(text("examples/README.md").count("(../docs/claims-and-limits.md)"), 1)
        self.assertIn("They are not evidence that the architecture works.", text("examples/README.md"))

    LEGACY = {
        "README.md": ("the-problem-in-one-invoice", "what-the-architecture-does-about-it", "status-and-limits", "what-a-pass-means-and-what-it-does-not", "the-smallest-useful-experiment", "where-to-go-next"),
        "docs/paper/00-overview.md": ("how-the-paper-is-organized",),
        "examples/07-authority-and-delegation/README.md": ("the-commit-check-six-times",),
        "examples/10-degraded-modes/README.md": ("the-three-fail-closed-evaluations",),
        "examples/README.md": ("reading-the-papers-abstract-notation",),
    }

    def test_each_renamed_or_merged_section_of_the_previous_release_still_has_its_anchor(self):
        for page, anchors in self.LEGACY.items():
            lines = text(page).split("\n")
            for anchor in anchors:
                self.assertIn('<a id="%s"></a>' % anchor, lines, "%s#%s" % (page, anchor))

    def test_an_anchor_sits_directly_above_the_heading_that_replaced_its_section(self):
        for page, anchors in self.LEGACY.items():
            if page == "docs/paper/00-overview.md":
                continue  # the chapter has no sections now: its anchor stands in front of the paragraph that points to the other routes
            lines = text(page).split("\n")
            for anchor in anchors:
                index = lines.index('<a id="%s"></a>' % anchor)
                following = [line for line in lines[index + 1:index + 4] if not line.startswith("<a id=")]
                self.assertTrue(following and following[0].startswith("## "), "%s#%s" % (page, anchor))

    #: Sections of v1.0.1 that were removed on purpose in v1.0.3 and v1.0.4 because they described how the repository was built or produced, not what it says.
    REMOVED_ON_PURPOSE = {"figures/README.md": {"how-the-figures-are-made", "changing-a-figure"}, "README.md": {"ai-assistance"}}

    def test_no_other_anchor_of_the_previous_release_was_lost(self):
        """Every other section anchor of v1.0.1 is still a heading of the same page, so that the list above, and the sections removed on purpose, are the whole list."""
        import subprocess
        try:
            tags = subprocess.run(["git", "-C", str(REPO), "tag", "--list", "v1.0.1"], capture_output=True, text=True, encoding="utf-8").stdout.split()
        except OSError:
            self.skipTest("git is not available")
        if "v1.0.1" not in tags:
            self.skipTest("the v1.0.1 tag is not in this checkout")

        def slug(heading):
            heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", heading))
            return re.sub(r"[^\w\- ]", "", re.sub(r"[`*_]", "", heading).strip().lower()).replace(" ", "-")

        def anchors(markdown):
            found, fenced = set(), False
            for line in markdown.split("\n"):
                if line.startswith("```"):
                    fenced = not fenced
                elif not fenced:
                    heading = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
                    found.update([slug(heading.group(1))] if heading else [])
                    found.update(re.findall(r'<a\s+(?:id|name)="([^"]+)"', line))
            return found

        listing = subprocess.run(["git", "-C", str(REPO), "ls-tree", "-r", "--name-only", "v1.0.1"], capture_output=True, text=True, encoding="utf-8").stdout.split("\n")
        lost = {}
        for page in (name for name in listing if name.endswith(".md") and (REPO / name).is_file()):
            earlier = subprocess.run(["git", "-C", str(REPO), "show", "v1.0.1:" + page], capture_output=True, text=True, encoding="utf-8").stdout
            gone = anchors(earlier) - anchors(text(page)) - self.REMOVED_ON_PURPOSE.get(page, set())
            if gone:
                lost[page] = sorted(gone)
        self.assertEqual(lost, {})

    def test_what_was_removed_on_purpose_is_gone_and_no_page_links_to_it(self):
        everything = "\n".join(text(other) for other in pages("*.md", "*/*.md", "*/*/*.md", "*/*/*/*.md"))
        for page, anchors in self.REMOVED_ON_PURPOSE.items():
            for anchor in anchors:
                self.assertNotIn("#" + anchor, everything, anchor)
                self.assertNotIn('id="%s"' % anchor, text(page), anchor)


class WordingThatStaysTrueToTheSchemaAndTheExamples(unittest.TestCase):
    """What the figures and the examples say about the receipt, the story and the data is what the schema and the data hold."""

    def figures(self):
        return {figure["id"]: figure for figure in json.loads(text("figures/figures.json"))["figures"]}

    def test_no_figure_calls_four_outcomes_the_only_states_a_receipt_has(self):
        """The receipt has five states: submitted, unknown, partial, completed_verified and not_executed_verified."""
        for figure_id, figure in self.figures().items():
            for key in ("caption", "alt", "description"):
                self.assertNotIn("one of four", figure.get(key, ""), "%s %s" % (figure_id, key))
        self.assertIn("submitted (business completion not yet established)", self.figures()["F05"]["description"])
        self.assertIn("submitted is the state before any of them", self.figures()["F06"]["caption"])
        for page in pages("docs/paper/*.md", "examples/*/README.md", "figures/README.md"):
            self.assertNotIn("records one of four states", text(page), page)
            self.assertNotIn("reaches one of four receipt states", text(page), page)

    def test_the_late_correction_figure_queues_the_release_under_the_approval(self):
        """An approval is not queued: the release is, under the approval, and the executor refuses the queued action at commit."""
        figure = self.figures()["F10"]
        self.assertNotIn("approval that is queued", figure["description"])
        self.assertNotIn("an approval is queued", figure["alt"])
        self.assertIn("release is queued under that approval", figure["description"])
        self.assertIn("a release is queued under an approval", figure["alt"])
        self.assertIn("The release is queued under that approval for a later run.", "\n".join(svg_words("F10-light.svg")).replace("\n", " "))

    def test_a_missing_gap_says_what_was_found_in_what_was_read_and_never_that_nothing_exists(self):
        """"missing" is not "negative": search coverage is not established, so the reason says that nothing was found in the sources that were read.
        Packet v2 also cites the corrected goods receipt, which is the warehouse's own record of that delivery, so only the carrier's proof is missing."""
        for name in ("11-late-correction/c04-PKT-0417-v2.json", "11-late-correction/c03-SEL-0417-v2.json", "06-assistant-response/response-PKT-0417-v2-template.json", "06-assistant-response/response-PKT-0417-v2-template.md"):
            body = (support.EXAMPLES / name).read_text(encoding="utf-8")
            self.assertNotIn("carrier or warehouse record", body, name)
            self.assertNotIn("exists in the readable sources", body, name)
            self.assertIn("No carrier record of the second delivery was found in the sources that were read", body, name)
            self.assertIn("in the corrected goods receipt, records it", body, name)
            self.assertIn("Search coverage is not established", body, name)
        for name in ("05-decision-packet/c04-PKT-0417-v1.json", "04-selection-and-missingness/c03-SEL-0417-v1.json", "06-assistant-response/response-PKT-0417-v1-template.json"):
            body = (support.EXAMPLES / name).read_text(encoding="utf-8")
            self.assertIn("No carrier or warehouse record of a second delivery was found in the sources that were read", body, "that was true when version 1 was written: " + name)
            self.assertNotIn("exists in the readable sources", body, name)

    def test_the_proposal_sentence_of_the_template_names_the_action_before_the_identifier(self):
        for name in ("06-assistant-response/response-PKT-0417-v2-template.md", "06-assistant-response/README.md"):
            body = (support.EXAMPLES / name).read_text(encoding="utf-8")
            self.assertIn("Proposed (not executed or approved): release payment on invoice INV-2026-0417 (proposal ACT-REL-0417 v2).", body, name)
            self.assertNotIn("release_payment on invoice", body, name)


class RoutesAreNumberedConsistently(unittest.TestCase):
    """A reader who follows "Next" through the paper meets each chapter under the number it has, and a guided route does not number some stops and not others."""

    PREVIOUS = re.compile(r"\[← (\d+)\. [^\]]+\]\((\d\d)-[^)]+\)")
    NEXT = re.compile(r"\[Next: (\d+)\. [^\]]+ →\]\((\d\d)-[^)]+\)")

    def test_a_chapter_numbers_the_next_chapter_as_it_numbers_the_previous_one(self):
        for number in range(15):
            relative = next(name for name in pages("docs/paper/[0-9]*.md") if name.startswith("docs/paper/%02d-" % number))
            lines = text(relative).rstrip().split("\n")
            top = lines[2]
            self.assertEqual(lines[-1], top, "%s: the line under the title and the last line are the same" % relative)
            previous, following = self.PREVIOUS.findall(top), self.NEXT.findall(top)
            self.assertEqual([(int(label), int(target)) for label, target in previous], [(number - 1, number - 1)] if number else [], relative)
            self.assertEqual([(int(label), int(target)) for label, target in following], [(number + 1, number + 1)] if number < 14 else [], relative)

    def test_the_guided_routes_use_chapter_numbers_in_words_and_number_no_topic(self):
        page = text("docs/README.md")
        paths = page.split("## Paths", 1)[1].split("\n## ", 1)[0]
        self.assertNotRegex(paths, r"\[\d+\. ", "a stop that is a chapter is not numbered inside a route: some stops would carry a number and the others none")
        self.assertNotIn("Short path", paths)
        topics = page.split("## Topics and where to read about them", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(re.findall(r"(?m)^\| \d+\. ", topics), [], "a topic number would read as a chapter number")


class ReferenceSurfacesKeepTheirIdentifiers(unittest.TestCase):
    def test_a_contract_page_and_the_contract_index_stay_identifier_first(self):
        index = text("contracts/README.md")
        for number, name in (("01", "Context"), ("02", "Evidence"), ("03", "Selection"), ("04", "Decision packet"), ("05", "Action proposal"), ("06", "Delegation"), ("07", "Execution receipt")):
            self.assertIn("[C%s %s]" % (number, name), index)
            page = next((REPO / "contracts").glob("c%s-*.md" % number))
            self.assertTrue(page.read_text(encoding="utf-8").startswith("# C%s %s\n" % (number, name)), page.name)

    def test_the_catalogue_and_the_oracles_keep_every_test_identifier(self):
        tests = json.loads(text("evaluation/catalogue/evaluation-tests.json"))
        self.assertEqual(sorted(entry["id"] for entry in tests), ["EV%02d" % n for n in range(1, 13)])
        for number in range(1, 13):
            self.assertIn("EV%02d" % number, text("evaluation/oracles.md"))

    def test_the_stable_identifiers_of_the_example_data_are_unchanged(self):
        for name in ("01-source-records/c02-GR-5521-v1.json", "05-decision-packet/c04-PKT-0417-v1.json", "08-blocked-action/c07-RCP-REL-0417-A-v1.json"):
            self.assertTrue((support.EXAMPLES / name).is_file(), name)
        self.assertIn('"contract_id": "C04"', text("examples/05-decision-packet/c04-PKT-0417-v1.json"))

    def test_the_diagnostic_codes_are_still_the_codes_of_the_reference_tables(self):
        scripts = text("scripts/README.md")
        for code in ("`AUTH008`", "`PKT005`", "`DISC005`", "`ROLE008`", "`RESP017`", "`ID005`"):
            self.assertIn(code, scripts)


class TheReadingPathDoesNotExplainHowTheRepositoryIsBuilt(unittest.TestCase):
    """An architect needs the figure, its caption and its description, not how the picture was drawn, rebuilt or checked, and not where the checks run.
    That belongs to the scripts, to the contributing guide and to one maintainer page that no reading path links to."""

    BUILD_WORDS = ("sync_figures", "check_figures", "svg_figures", "figures/src", "Generated by scripts/", "Wide drawing for a large screen", "How the figures are made")
    #: Pages that may name the build tools: the places a contributor or a maintainer goes to, the script reference, the security policy, the history of changes.
    MAINTAINER_PAGES = ("CONTRIBUTING.md", "docs/maintainers.md", "scripts/README.md", "SECURITY.md", "CHANGELOG.md", "figures/README.md")

    def everything(self):
        return pages("*.md", "*/*.md", "*/*/*.md", "*/*/*/*.md")

    def test_no_reading_page_describes_how_a_figure_is_drawn_rebuilt_or_checked(self):
        found = [(page, word) for page in self.everything() if page not in self.MAINTAINER_PAGES for word in self.BUILD_WORDS if word in text(page)]
        self.assertEqual(found, [])

    def test_the_figures_page_is_a_gallery_with_its_editable_sources_named_once(self):
        page = text("figures/README.md")
        self.assertEqual(re.findall(r"(?m)^(#{1,2}) (.+)$", page), [("#", "Figures"), ("##", "Gallery")])
        for word in ("sync_figures", "check_figures", "Wide drawing", "Generated by"):
            self.assertNotIn(word, page)
        self.assertEqual(page.count("](src/svg_figures.py)"), 1)

    def test_a_page_that_shows_a_figure_carries_no_note_about_how_it_was_generated(self):
        for page in self.everything():
            for block in re.findall(r"<!-- figure:\w+:start -->(.*?)<!-- figure:\w+:end -->", text(page), flags=re.S):
                self.assertNotIn("<!--", block, page)
                self.assertNotRegex(block, r"(?i)\.py\b|\bscripts/|\bgenerated\b|regenerat", page)

    def test_the_guides_do_not_repeat_which_platforms_and_python_versions_the_checks_run_on(self):
        found = [(page, word) for page in self.everything() if page not in ("docs/maintainers.md", "CHANGELOG.md") for word in ("Ubuntu", "Python 3.14") if word in text(page)]
        self.assertEqual(found, [])

    def test_the_maintainer_page_is_linked_from_the_contributing_guide_and_from_no_reading_page(self):
        linking = [page for page in self.everything() if page != "docs/maintainers.md" and re.search(r"\]\([^)]*maintainers\.md", text(page))]
        self.assertEqual(linking, ["CONTRIBUTING.md"])

    def test_the_contributing_guide_stays_short_and_holds_no_release_procedure(self):
        guide = text("CONTRIBUTING.md")
        self.assertLess(len(guide.splitlines()), 60)
        for word in ("release", "tag ", "merge commit"):
            self.assertNotIn(word, guide.lower().replace("see the release", ""), word)


class WhatWasTakenOutOfTheReaderPagesStaysOut(unittest.TestCase):
    """Two things that did not help a reader were taken out in v1.0.4, and nothing replaced them."""

    def test_the_readme_has_no_section_on_how_the_repository_was_produced(self):
        self.assertNotRegex(text("README.md"), r"(?mi)^#{1,6}\s+AI assistance\b")

    def test_example_05_states_what_its_claim_check_leaves_out_without_naming_a_release(self):
        page = text("examples/05-decision-packet/README.md")
        self.assertIn("only with a structured assertion beside its free text, which would change the schema.", page)
        self.assertNotRegex(page, r"\bv\d+\.\d+\.\d+\b|for a later version")


if __name__ == "__main__":
    unittest.main()
