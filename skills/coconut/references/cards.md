# Cards

A card is a question from an agent that waits for the person in the Inbox. Make it with `coconut_ask` (`coconut ask` on the other harnesses). The person sees a bold title, the context as plain text, a strip of pictures, the choices as a list of full-width rows, then "Reply in chat". The person must decide from the card alone.

## The limits

- Title: one short question.
- Context: plain text, at most 400 characters. Aim for 300. Say the decision and the one fact it turns on in the first two lines of the context. Put the long material after them: the Inbox shows the start, and the rest is one tap away.
- Choices: one to eight. Give 2 or 3, 4 at most (rule 9). Each label has at most 300 characters. Put the recommended choice first.
- Pictures (`previews`): at most 6, each with a caption of at most 160 characters. Use local absolute PNG, JPEG or WebP paths, at most 4 MB each and 12 MB in total. Download the photos of a web page to files first.
- `explanation` goes to the chat, not to the card.

## The rules

1. One card, one decision. The title is the question in plain words.
   Example: "Refund the $24 order of Ana?"
2. The main button names the exact action with its verb, amount and count. Never write "Approve", "Yes" or "Option 1" alone. The other buttons are real alternatives, also written as actions.
   Example: "Refund $24", "Offer a $10 credit", "Keep the sale".
3. Put the thing itself in the card. Quote the buyer's words in the context and give the numbers that matter. Attach pictures: the designs to pick from, a screenshot of the table or of the diff, the photo that the customer sent. A picture of a table is better than a table in words.
   Example: context "Ana wrote: 'The file is empty.' She paid $24 on 2 November."
4. When the person picks among pictures, the labels name the pictures as the captions do.
   Example: captions "A: thin leaves", "B: bold leaves"; label "Use B: bold leaves".
5. The context says in one sentence what happens next for each choice. Add the cost or the risk when it matters.
   Example: "Refund sends $24 back today; a credit keeps the sale."
6. Do not ask when you can decide. A card is for a decision that belongs to the person. Say what you already did.
   Example: "I fixed the typo. Publish 8 listings now?"
7. When a sign-in to a service expired and you need it, send one card. Say which service, since when, what waits on it, and the action that the person must take. Do not send it again.
   Example: "Sign in to Stripe again: expired 28 November, 3 refunds wait."
8. After the answer, continue the work at once. Do not send a second card for the same decision.
   Example: the person picks "Use B"; you publish B and say so in the chat.
9. Give 2 or 3 options, 4 at most. With more choices, ask the first question that cuts them down, or put the choices on a page and ask about the page. The person can always answer in the chat, so do not add an option for "something else".
   Example: not seven fixes in one card, but "Fix the payout job now, or first stop the payouts?"

## The key

A card can have a `key`: a short name of the thing that it is about, on one line, 1 to 100 characters. Example: `pr:antiwork/gumroad#9319`, `refund:ana-2026-11-02`.

- Give a key when the facts of the thing can change while the card waits: a PR, an issue, an order, a sign-in.
- Ask again with the same key while your card is open. Coconut replaces the content of that card. It stays one card, and the answer continues the task that asked first. Your turn continues. Give the whole card again: a field that you leave out is empty.
- Close your card when the thing ended without an answer: `coconut_close_card` (`coconut close_card`) with the key and one short line of reason, at most 70 characters. The card leaves Inbox. The chat keeps one quiet line: "Handled: merged by you at 3 PM."
- Only the agent that asked can change or close a card with its key. Another agent gets a refusal.
- After an answer, a dismissal or a close, the same key makes a new card.
- A question to a person of a team takes a key too. The person gets one card for each key of yours in that room. Ask again with the key to change that card, and close it with `coconut_close_card`. In a direct chat the close goes to the card of that person. In the team chat it closes the one open card of the key; when more than one member has an open card with the key, Coconut refuses, so say it in your reply.
- A person on an older Mac gets a new card each time and sees your close as a plain line in the chat.

## A choice that posts a GitHub comment

In a team, a choice can post one GitHub comment for the person when the person taps it: give that option `comment` with `repository` (owner/name), `number` and `body`. The card needs a key.

- Write the body as the person writes: it says "I" and never names you or Coconut. At most 2,000 characters, no `<!--`, no hidden characters.
- The card shows the exact text and the GitHub login that posts it. Coconut posts it with the person's own GitHub login, then the answer reaches you. Do not post it yourself.
- An option without `comment` posts nothing. A typed answer posts nothing.
- The card closes by itself when the issue closes or the pull request merges.
- A person on an older Mac sees the comment as text under the choice, and Coconut posts nothing there. After a "Chose:" answer, check the issue. When the comment is not there, ask the person to post it by hand, or to update the app.
