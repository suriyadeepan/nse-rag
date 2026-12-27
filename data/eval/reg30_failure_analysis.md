# F09.4 gemma v2 failure analysis (300 agent-labelled rows, 2026-12-28)

Final v2: accuracy 67.3% overall (81.4% on KEEP/DROP-labelled rows),
KEEP precision 0.559, recall 0.879, dangerous KEEP->DROP 7/91 (7.7%),
DROP accuracy 0.767, REVIEW rate 0.103. v1->v2: fixed 67, broke 10 (net +57).

## Patterns in the 98 errors

1. **REVIEW is the failure sink (57 of 98 errors).** Of 80 rows I labelled
   REVIEW, the model agreed only 23 times (KEEP 37, DROP 20). Two causes:
   (a) my REVIEW often meant "evidence truncated in my labelling view"
   (240-char voice display) while the classifier sees up to 2,000 chars —
   evidence asymmetry inflates disagreement; (b) the model under-uses
   REVIEW (31/300 predictions) and commits on borderline cases.
2. **Tax/litigation orders are the worst title clusters:**
   "Action(s) taken or orders passed" 10/14 wrong (71%),
   "Pendency of Litigation(s)" 8/14 (57%). `regulatory_enforcement` is the
   top error category (27). Root cause: materiality of a ₹ amount needs
   company-size context neither labeler nor model has; my implicit rule
   (large quantified demand = KEEP, small penalty = DROP, amount unseen =
   REVIEW) is not reproducible from the text alone. This is partly
   label-definition noise, not pure model error.
3. **Meeting/agreement process documents:** "Shareholders meeting" 8/14
   wrong, "Agreements" 5/8. Notices and committee approvals (e.g. fund-raise
   committee approving a bond issue) — I labelled REVIEW (outcome/amount
   pending), model KEEPs as material fund-raising.
4. **Spec-silent categories:** dividend declarations (I: KEEP, model: DROP
   "routine"), internal upstream mergers of wholly-owned subsidiaries
   (I: KEEP as mna, model: DROP "internal reorganisation" — arguably the
   model is right). Small counts, but they show label-rule ambiguity.
5. **Confidence is uninformative:** median 0.95 on errors vs 1.00 on
   correct; the 0.60 threshold separates almost nothing. 8 rows were
   invalid-output REVIEWs (confidence None).
6. **Category/decision inconsistency is rare:** 2 KEEP predictions carried
   routine categories (both wrong), 6 DROP carried material categories.
   A deterministic consistency guard (routine category + KEEP -> REVIEW)
   would fix ~2 rows — not worth complexity now.
7. **Missing voiceSummary is NOT the problem:** error rate 17% without it
   vs 34% with it (empty-voice rows are mostly mechanical clarifications
   decidable from category alone).

## Bottom line
The dangerous error direction is rare and halved by prompt v2
(KEEP->DROP 13.2% -> 7.7% of the KEEP class). Most remaining disagreement
concentrates where the *label rule itself* is ambiguous (REVIEW boundary,
rupee-materiality without company size, dividends, internal mergers) —
i.e. the ceiling here is label-definition noise from agent labelling
(A016.2), not just model quality. Human-labelled gold would be needed to
measure true accuracy; production default-on remains a separate approval.
