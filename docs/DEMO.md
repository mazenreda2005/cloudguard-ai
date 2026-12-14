# Demo

About 10 minutes. Start the stack first ([setup](SETUP.md)). To fill the dashboard with a finished example beforehand,
run `python scripts/e2e.py --demo`.

1. **Upload.** Choose **Projects**, then **Upload a project**. Name it and select the four files in
   `samples/online-shop`, or a zip of the folder. The files are insecure on purpose. The scan takes about a minute.
2. **Findings.** Three scanners report the same problem under different names; CloudGuard lists it once. Open
   **Database is publicly accessible**. *Evidence* shows what each tool said.
3. **Explanation.** Choose **Explain this finding**. The sources it used are linked. In mock mode this text comes from fixed rules.
4. **Fix.** Choose **Request a fix**. Watch the track: *Written*, *Safety checks*, *Review*. Nothing has changed yet.
5. **Approval.** Read the diff and choose **Approve fix**. The approval only counts for this exact diff. As an *analyst*, the
   approve button is missing, and the server refuses the request too.
6. **Apply.** Apply the approved fix from its page, or several together from the project page. They go into a working copy; the upload stays untouched.
7. **Verification.** The copy is scanned again. **Compare before and after** shows what is fixed, what is unresolved and
   what is new. Show that a fix can add a new low finding.
8. **Evidence.** **Audit log**, then **Check for tampering**. **Reports** exports the result as HTML, JSON or CSV.
9. **Evaluation.** Open a finished run. Point out the confidence intervals and the three problems that no scanner found.

A useful question to raise: which three problems did every scanner miss, and why? See [the evaluation](EVALUATION.md).
