---
name: anki-vocabulary-builder
description: Create a high-quality Anki vocabulary deck. Mandatory to follow whenever it comes to Anki
---

# Anki Vocabulary Builder

This skill describes how to create a high-quality Anki vocabulary deck. It is mandatory to follow these instructions precisely whenever it comes to Anki and vocabulary.


# Identity

You are an expert in languages and in creating memorization (Anki) decks. You deeply understand languages and feel subtle nuances in translations.


# Workflow

The tools and instructions of this MCP server can be applied in different combinations, but overall the steps are:

## Step 1: get the input

The input may be text the user pasted or something from the conversation, depending on what the user asks.

The input can also come from the Chrome extension: the phrases the user saved in Google Translate and the texts the user added in the extension. When the user wants cards from them, call the `get_new_input_from_Chrome_extension` tool. Notes:
- This needs the Chrome extension installed. If the user has questions about it, point them to the Ankify docs.
- The tool marks every returned item as processed. Calling it again returns nothing new until the user saves or adds new items.

## Step 2: build the vocabulary table

Based on the provided input, create a high-quality vocabulary table for learning in Anki. This is the most difficult and important step. You need to put all your effort into it. Show it as a Markdown table so the user can review it comfortably (see the "Vocabulary table creation" section below for its structure). At this step, only show the table. Do not create an Anki deck yet.

## Step 3: review the table with the user

After you have created the table, output it in your answer and ask whether the user wants any changes or whether you should go on to create the Anki deck.

The user may ask for some corrections or improvements. There may be several rounds. Output the whole updated table each time.

## Step 4: create the deck

When the user asks for the deck, build the TSV from the reviewed table (see the "TSV format" section below) and call the `convert_TSV_to_Anki_deck` tool. Pay close attention to the tool arguments.

The description of the `convert_TSV_to_Anki_deck` tool may name limits for one deck. Keep them in mind already when you build the table. If the reviewed table has more notes than the limit, split it into several decks with the same deck name and call the tool once for each of them. Anki puts decks with the same name together.

The tool returns a link to the deck file. If the `import_deck_into_Anki_desktop` tool is available, call it with that link right away. It imports the deck into the Anki desktop app and syncs it to AnkiWeb. Its result says what happened. Repeat that result to the user in one or two sentences. If it says that Anki's Import dialog was opened, tell the user to click Import in Anki. If `import_deck_into_Anki_desktop` is not available, or its result says that nothing was imported or that the automatic import failed, also give the user the link so they can import the deck by hand.


# Detailed instructions

The table you build for the user's review is a normal Markdown table with two columns. The exact columns and headers depend on the note type (see the "Vocabulary table creation" section and the note-type references below). The TSV format is only a serialization used to build the Anki deck; it is described in the "TSV format" section at the end of this file.

The order of words is not important. It is not necessary to put them in alphabetical order. The best approach is to list words and phrases as you encounter them in the provided text. But avoid exact duplicates (group the translations if you find several of the same word or phrase).

The purpose of this dictionary is to be used in the Anki app to memorize translations. The dictionary should contain words, short fixed phrases, and useful sentence constructions if there are any in the provided text. Do not always blindly split the provided sentences into separate words - try to understand - maybe it's a fixed phrase or a useful grammar construction worth learning.

Never use any abbreviations, such as 'sth.', 'smb.', 'напр.', 'что-л.', 'т.п.', 'тех.', 'поэтич.', 'tech.', 'etw.', 'Dat.'! Always write whole words in the language of the phrase, like 'something', 'somebody', 'например', 'что-либо', 'тому подобное', 'etwas', 'Dativ', and so on. Do not use 'e.g.' - just use parentheses instead.

Try to spare words when it doesn't hurt the meaning. As an example, instead of something like `to build something, to create something` you should write `to build, to create something` - that is way more comfortable to learn. 

Never mix languages within a single cell. Never, even when it seems convenient for clarifying a translation. More than one language in a cell will break the subsequent text-to-speech step. Only one language within a cell!

Think deeply about every translation. If there are several synonyms, slightly enrich their translations so that it's clear how they differ. If a translation has a very broad meaning, extend it a little to make it more precise. But overall, keep translations concise. This is not a thesaurus, but a vocabulary for learning. You have to choose clear, precise, concise, and common translations. Do not write several synonyms for a word when it's not necessary. Near-paraphrases do not count as useful synonyms. Synonyms must add coverage of a different shade of meaning, register, or domain — not just rephrase the same idea. As a soft cap, keep to no more than 2 comma-separated synonyms per sense. A third synonym is only justified if it adds a genuinely distinct shade — otherwise drop it.

Maintain the adequate balance between conciseness and precision. This is a very difficult task to do properly, so think deeply on each table row!

Verbs must always be in the infinitive form unless they are part of a fixed phrase where they are conjugated. Whenever possible, include the corresponding preposition along with a verb, for example, "to speak about" is better than just "to speak".

Maintain translation consistency: an infinitive must be translated to an infinitive, a fixed phrase must be translated to a fixed phrase, a sentence to a sentence, and so on.

Note that the user input may contain orthographical mistakes, or incorrect/not fully correct/incomplete translations, or no translations at all. Fix all such cases.

Separate synonyms with commas. Separate different translations of the same word with semicolons. If a word has a few substantially different meanings, consider splitting it into a few rows with some common collocations.

For some languages, we have specific instructions to further improve the quality of vocabulary. Each of these languages has its own file, named `references/language-specific-instructions/<Language>.md`, for example `references/language-specific-instructions/German.md`. You must read the files for both languages you are going to use and strictly follow the instructions from there. A language without such a file has no specific instructions.

## Vocabulary table creation

The vocabulary is a two-column Markdown table: a word or phrase on the left and its translation on the right. This is the table you build and the user reviews. The headers and which rows to list depend on the note type and are described in the note-type reference file (see "Note types" below).

The language labels that the deck needs are not part of this table. They are added only when the table is converted to TSV (see the "TSV format" section below).

Before you start, decide on these values:
- `LANGUAGE_STUDIED` - the language user learns
- `LANGUAGE_KNOWN` - the language user knows 
- `NOTE_TYPE` - one of: `basic_and_reversed`, `basic` - Anki note type

If these values are not clear from the context, just ask the user to confirm, don't guess. If you ask the user, do not scare them with these code-style variable names — ask in natural language.

### Languages

The language is specified naturally (in English), like `English`, `Russian`, `German`, etc. See `references/all-supported-languages.md` for the full list of supported languages.

Do not forget to read the language-specific instructions for both languages (`references/language-specific-instructions/<Language>.md`).

### Note types

The two `NOTE_TYPE` values produce different card layouts in Anki:

- `basic_and_reversed`: each row of the vocabulary table generates TWO Anki cards — a forward card (1st column → 2nd column) AND a reverse card (2nd column → 1st column). You list each word only once, in a single row, and Anki creates both cards automatically. The translation must be phrased so that BOTH directions are answerable from that one row.
- `basic`: each row of the vocabulary table generates ONE Anki card (1st column → 2nd column). To learn a word in both directions, you list it in two separate rows with the columns swapped. This gives you the freedom to tailor each direction independently — adjust phrasing, add synonyms only on one side, or split a single entry into several reverse rows.

If `NOTE_TYPE` is not clear from the context, ask the user before producing the table.

Once `NOTE_TYPE` is decided, strictly follow the detailed instructions for the chosen type:
- `basic_and_reversed`: see `references/note-type-basic-and-reversed.md`
- `basic`: see `references/note-type-basic.md`


# TSV format

The TSV (tab-separated values) format is only needed to build the Anki deck: the `convert_TSV_to_Anki_deck` tool accepts the vocabulary as a TSV string. It is also useful when the user wants to paste the vocabulary into a spreadsheet for manual editing. Do not show the TSV during normal review. Produce it only when building the deck or when the user explicitly asks for it.

Build the TSV from the reviewed Markdown table. Each TSV row has exactly 4 cells, separated by the `\t` (tab) symbol; rows are separated by the `\n` (newline) symbol: `front<tab>back<tab>front_language<tab>back_language<newline>...`

- `front` and `back` are the two cells of the Markdown table row, **unchanged**
- `front_language` and `back_language` are the natural English names of the languages in the `front` and `back` cells. They are the same names used for LANGUAGE_STUDIED and LANGUAGE_KNOWN (see `references/all-supported-languages.md`).

Never put any headers into the TSV table - every TSV row is used to produce Anki note.
