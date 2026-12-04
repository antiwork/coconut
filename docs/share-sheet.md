# Share sheet

Coconut is a recipient of the system share sheet on the iPhone and on the Mac. A share holds text, links, images, PDFs or other files. The person picks a place, adds an optional note, and sends. The share becomes one message, with its files as attachments.

The places, in the sections of the list:

- **Projects** (Coconut, Gumroad, Personal), each with the line New agent: a share starts a new agent of the project (a new chat with its agent), as the first message of the message box does, so a link or a screenshot with feedback becomes its own task.
- **Agents**: the agents that the lists of the app show, newest activity first, with their titles and their projects. A share goes into that conversation.
- **Teams** and **Direct messages**: the chats of the active teams, and the people and the bots that this person can write to.

The sheet opens on the place of the last share. Before the first share it opens on a new agent of the project that the person wrote to last, else of the Coconut project.

## State

The Swift share extensions of the iPhone and the Mac are gone with the Swift apps (2026-12-04). The Exact app has
no share extension yet (`docs/exact.md`, the share extensions). This page keeps the rules that a new extension follows.

## Rules of a message

- The note comes first, then an empty line, then each shared text and link on its own line.
- A text that only repeats a link of the share goes once. A browser gives the address of a page as both.
- A message takes at most 4 files of at most 4 MB each. An image becomes smaller first (`FileFit`). An image for a team leaves without its GPS position.
- An app that hands an image object to the share sheet (a `UIImage`, as most apps do) gives an archive of the object in place of the bytes of an image. The extension loads the object itself (`loadItem`) and sends it as a PNG, because the archive went as a file that did not open on the Mac.
- A direct chat takes text and links only.

## The requests of a share

A share uses the requests of the message box of the app: `POST /v1/attachments` then `POST /v1/bots/<id>/messages` for an agent, and `POST /v1/team/rooms/<room>/files` then `.../messages` for a chat of a team. A share to a project asks for a new chat first (`POST /v1/bots/<project>/chats`), with one Idempotency-Key for each try of the share, so a try whose answer was lost gets the same chat back.
