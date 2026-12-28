"""Curriculum integrity and end-to-end strict i+1 mathematical proof."""

from tutor.base_vocab import BASE_VOCAB, get_base_lemmas, get_translations_map
from tutor.curriculum_data import PHASE_1_TOPICS, PHASE_2_PREVIEW, get_all_topic_target_lemmas
from tutor.diagnostic import initial_known_vocabulary
from tutor.tokenizer import analyze_sentence


class TestCurriculumStructure:
    def test_has_15_phase_1_topics_and_phase_2_toefl_2026_preview(self):
        assert len(PHASE_1_TOPICS) == 15
        ids = [t.id for t in PHASE_1_TOPICS]
        assert len(set(ids)) == 15
        assert len(PHASE_2_PREVIEW) == 4
        # Ensure no obsolete pre-2026 TOEFL terms appear as active practice items
        preview_blob = " ".join(str(p) for p in PHASE_2_PREVIEW).lower()
        assert "700 palavras" not in preview_blob
        assert "0-120" not in preview_blob
        assert "complete the words" in preview_blob
        assert "build a sentence" in preview_blob
        assert "write an email" in preview_blob
        assert "academic discussion" in preview_blob

    def test_base_vocab_is_substantial_and_translated(self):
        assert len(BASE_VOCAB) >= 650
        lemmas = [item[0].lower() for item in BASE_VOCAB]
        assert len(lemmas) == len(set(lemmas)), "Duplicate lemmas found in BASE_VOCAB"
        translations = get_translations_map()
        assert len(translations) >= 650
        assert translations["she"]
        assert translations["work"]
        assert translations["analyze"]
        assert translations["syllabus"]

    def test_prerequisite_graph_is_valid_acyclic_dag(self):
        by_id = {t.id: t for t in PHASE_1_TOPICS}
        for topic in PHASE_1_TOPICS:
            for req in topic.prerequisites:
                assert req in by_id, f"Missing prereq {req} in {topic.id}"

        visiting = set()
        visited = set()

        def dfs(tid: str):
            assert tid not in visiting, f"Cycle detected at {tid}"
            if tid in visited:
                return
            visiting.add(tid)
            for req in by_id[tid].prerequisites:
                dfs(req)
            visiting.remove(tid)
            visited.add(tid)

        for topic in PHASE_1_TOPICS:
            dfs(topic.id)
        assert len(visited) == len(PHASE_1_TOPICS)

    def test_every_topic_has_concise_content_exercises_remedial_and_new_vocab(self):
        for topic in PHASE_1_TOPICS:
            assert topic.title
            assert topic.explanation_pt
            assert topic.explanation_en
            assert topic.toefl_link
            assert len(topic.examples) >= 6, f"{topic.id} needs >= 6 examples"
            assert len(topic.new_vocab) >= 1
            main_exercises = [ex for ex in topic.exercises if not ex.remedial]
            remedial_exercises = [ex for ex in topic.exercises if ex.remedial]
            assert len(main_exercises) >= 4, f"{topic.id} needs >= 4 main exercises"
            assert len(remedial_exercises) >= 1, f"{topic.id} needs >= 1 remedial exercise"
            for v in topic.new_vocab:
                assert v.pt_meaning, f"Missing PT translation for {v.lemma} in {topic.id}"


class TestEndToEndStrictIPlus1Proof:
    def test_every_example_and_exercise_satisfies_strict_i_plus_1_progression(self):
        base = get_base_lemmas()
        all_targets = get_all_topic_target_lemmas()
        known = initial_known_vocabulary(
            base_lemmas=base,
            mastered_topic_targets=set(),
            all_topic_targets=all_targets,
        )

        violations = []
        for topic in PHASE_1_TOPICS:
            # Check examples
            for ex_sent in topic.examples:
                res = analyze_sentence(ex_sent, known)
                if res.unknown_count > 1:
                    violations.append(
                        f"{topic.id} example '{ex_sent}' has {res.unknown_count} unknown: {res.unknown_lemmas}"
                    )

            # Check exercises
            for ex in topic.exercises:
                if ex.type == "free_write":
                    continue
                if ex.type in {"fill_blank", "complete_word"}:
                    cleaned = " ".join(tok for tok in ex.sentence.split() if "_" not in tok)
                else:
                    cleaned = ex.sentence
                res = analyze_sentence(cleaned, known)
                if res.unknown_count > 1:
                    violations.append(
                        f"{topic.id}/{ex.id} '{cleaned}' has {res.unknown_count} unknown: {res.unknown_lemmas}"
                    )

            # Simulate mastering the topic: promote its new_vocab into known set
            for v in topic.new_vocab:
                known.add(v.lemma.lower())

        assert not violations, "Strict i+1 violations found:\n" + "\n".join(violations)

    def test_topics_after_g02_recycle_he_she_it(self):
        g02_index = next(i for i, t in enumerate(PHASE_1_TOPICS) if t.id == "g02_present_simple_3rd")
        later_topics = PHASE_1_TOPICS[g02_index + 1 :]
        recycling_count = 0
        for topic in later_topics:
            tags = {tag for ex in topic.exercises for tag in ex.grammar_tags}
            if "he_she_it" in tags:
                recycling_count += 1
        # At least 80% of topics after g02 recycle he_she_it explicitly
        assert recycling_count >= len(later_topics) * 0.8
