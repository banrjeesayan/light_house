# Insights Copilot User Guide

Use Insights Copilot to ask questions about Shree Mart’s synthetic store data, check the SQL behind an answer, and save reports for later. The local demo includes an owner account and one manager account for each store.

## 1. Start Insights Copilot

In your terminal, run the following commands from this computer.

```sh
cd ~/Desktop/LightHouse
.venv312/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8766
```

Wait for **Application startup complete**, then open [Insights Copilot](http://127.0.0.1:8766). Keep the terminal open while you use it. If the app already opens at that address, you can use the running server. For a fresh installation without `.venv312`, follow the setup commands in the [README](../README.md).

The app opens on **Reports**. Select **Overview** in the sidebar to see the dashboard. For a fresh checkout, run the React build commands in the README before starting FastAPI.

## 2. Enable Gemini if you want to use it

1. Open `.env` in the `LightHouse` folder. The leading dot may hide it in your file manager.
2. Put your Gemini API key after the `=` in `GEMINI_API_KEYS=` and save the file. Leave it blank to use the local demo analysis worker.
3. Ask a new analytics question. The app reads `.env` for the next request, so you can keep the same server running.
4. In the answer, expand **Metric definition** and look for **Analysis worker**. **Gemini · gemini-3.5-flash-lite** means Gemini produced the table and explanation. **Agents SDK fixture** means the local model produced them. Both use verified aggregates.

Gemini's query agents receive scoped plans and SQL scaffolds. The analyst receives unlabeled aggregates. The app enforces store access and checks the SQL, totals, and final answer locally.

## 3. Choose an account and store

The local demo opens as **Mrs. Rao**. Use the account picker at the bottom of the sidebar to switch users. Choose an account, enter `demo`, and select **Sign in**.

| Account | Store access |
| --- | --- |
| Mrs. Rao | All stores. Can schedule reports, approve sharing, and publish metric definitions. |
| Anika Shah | Store A |
| Ravi Patel | Store B |
| Meera Iyer | Store C |

On **Overview**, use the store dropdown to set the dashboard scope. Select a metric card to see its figures and supporting queries. Select **View close details** to see daily watch findings.

## 4. Ask a question and check the answer

1. In **Insights Copilot**, enter **How was last week compared with the week before?** and send it. On a narrow screen, select **Copilot** to open the panel.
2. Read the period, stores, and result table. With the default Monday week start and the sandbox business date of **December 1, 2026**, “last week” is November 23–29, 2026.
3. Expand **Metric definition** to see the calculation and its version. Expand **Verified queries** to see the SQL, parameters, and store scope.
4. Expand **Tie-out** to compare the SQL totals with the close ledger. **Coverage review** means the answer has missing or conflicting data. The note identifies the affected period or store when that information is available.
5. Stay in the same chat and ask **Break that down by cashier** or **Only the weekend**. Use the **+** button in the Copilot header to start a fresh conversation.

Try **Why did margin drop last week?** and reply **Use gross margin** when asked to clarify. Open **Ranked evidence** to see the edible-oil cost increase and Store B discount pattern. To check manager permissions, sign in as Ravi Patel and ask **Show sales at Store C last week**. The app should refuse that store request.

## 5. Save a report

1. Ask **Show net sales last month** as Mrs. Rao.
2. Select **Save report** beneath the verified answer.
3. Go to **Reports → Saved reports** and select **Open** beside the report. Check the period, scope, definition, and SQL in the saved result.

## 6. Share a report with the accountant

1. While signed in as Mrs. Rao, open a saved report and select **Share with accountant**.
2. In the Copilot preview, check the report name, period, scope, and recipient `accounts@shreemart.example`. The share preview identifies the delivery as mock email with customer data excluded.
3. Select **Approve share** to record the delivery, or **Decline** to cancel it.
4. Open **Reports → Delivery log** and look for **Mock delivered**. That entry is the sandbox’s delivery record.

## 7. Schedule a report and replay a sandbox event

1. As Mrs. Rao, open a saved report and select **Schedule after close** or **Schedule Mondays**.
2. Open **Reports → Schedules** and check that the schedule is active.
3. Open **Reports → Daily watch & digest**. Choose an event that matches your schedule. These demo buttons replay fixed dates, so schedule the report before replaying the event you want to use.

| Demo event | What to review |
| --- | --- |
| **26 Nov close** | Store C is missing a billing shift. |
| **29 Nov close** | Store A has unusual voids. The watch also checks returns, discounts, margins, and stock-outs. |
| **30 Nov week start** | The owner digest compares the previous two weeks and summarizes ranked evidence. |

4. Open the delivered note in **Daily watch & digest**. For a scheduled report, return to **Schedules** and select **Open run**. If the result is still processing, refresh the page after a few seconds.
5. Replaying the same event again should report that it is already queued or complete. To try a day-close schedule after replaying one close, use the other unused close. Select **Cancel** beside an active schedule to stop future runs.

## 8. Manage memory and metric definitions

- Open **Memory & glossary → Preferences** to set the week start, financial year, or default store for chat. Select **Save**.
- Open **Past cases** to view previously verified questions and queries. Select **Clear my memory** and confirm if you want to delete your chat threads, past cases, and preferences. Saved reports and their delivery records remain in Reports.
- To try vector search, ask **Show sales by category at Store B last week**, start a new chat with **+**, and ask it again. The second answer should show **Similar past case via Qdrant** alongside the fresh query result.
- As Mrs. Rao, choose a calculation under **Metric definitions** and select **Publish version**. For example, switch Sales to **Sales incl. GST**. New questions use that version. Open **Version history** to compare definitions, or look for **Old definition** on saved reports that used the previous calculation.
- Select **Add metric** to publish a named formula. For **Profit per bill**, use `(net_sales - purchase_cost) / bill_count` and select **INR**. Ask “Profit per bill at Store B last week” to see the result and its independent close-ledger check. Use **Edit formula** to publish a correction.

## 9. Stop the app or interpret the terminal logs

Press **Ctrl+C** in the terminal that launched Insights Copilot to stop it. Start it again with the same command. Your saved reports, schedules, and chat state are stored locally.

| What you see | What to do |
| --- | --- |
| `No module named 'lighthouse'` | Run the command in step 1 with `app.main:app`. The application code is in `app/`. |
| Browser cannot connect | Start the server and use the URL printed by Uvicorn. |
| `Address already in use` | Open the existing app URL if Insights Copilot is already running. If another application owns the port, change `--port` and open the corresponding URL. |
| Qdrant reports `already accessed by another instance` | Open the existing app, or press **Ctrl+C** in its terminal before starting a new instance. The local Qdrant database is shared across ports, so only one instance can use the data folder at a time. |
| `CallToolRequest` | The app is calling a local MCP tool. Check **Analysis worker** in the answer to identify the model provider. |
| `GET /favicon.ico` returns `404` | The browser requested a tab icon. If the page itself loads, continue using the app. |
| A new answer shows **Agents SDK fixture** after you added a key | Check that `GEMINI_API_KEYS` has a value in the project-root `.env`, then send a new analytics question. If Gemini fails or times out, the app uses the fixture to finish the answer. |
