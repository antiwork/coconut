---
name: Memory care
when: 30 3 * * *
---
First go to your home, the folder that holds `memory/` (on mote, `mote home` prints it), and run this command there:

    [ "$(date +%u)" = 7 ] && echo all; find memory $(ls -d sources 2>/dev/null) -type f -mtime -1

If it reports that `memory` is missing, reply with that in one line and stop. If it prints nothing, stop now and reply with nothing. Otherwise care for the files of `memory/`, as the guide `references/memory.md` of the skill coconut describes them:

1. Run `head -n 1 memory/*.md` to see each name and its first line. Read the files that the command printed and the files on the same topic. When the command printed `all`, read every file.
2. Doubles: two files on one topic. Put the facts in the file with the better name, and keep each source. Do not delete the other file: add the last line `> Check: double of <file>, delete?` to it.
3. Contradictions: two files, or a file and its source, that say different things about one fact. Add the last line `> Check: <the two claims and their files>` to the file. Do not choose.
4. Old files: a date that passed, or a fact that a newer source replaced. When the newer source is clear, write the new fact and keep the old one in one line with its date. Otherwise add the last line `> Check: old?`. Do not change a fact that has a line `Kept by the person`.
5. Names and first lines: give a file a name that says its topic, and a first line that says its main fact.
6. Never delete a file. Never change a file of `sources/`. A deletion is a question for the person.
7. Run `grep -rn "^> Check:" memory`. Remove a line that is solved.

Reply only when this run added a line `> Check:`. Do not repeat a question of an earlier run. Say in at most three lines what the person must decide. Otherwise reply with nothing.
