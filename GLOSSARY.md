# Tesserae Karakeep Widgets

A family of Tesserae widgets that show, at a glance, what is saved in a user's Karakeep on an e-ink dashboard. Display only: nothing is ever written back to Karakeep.

## Karakeep side

**Karakeep Instance**:
One Karakeep server (and account on it) the widgets read from, identified by a user-chosen name, its base URL and its API Key; self-hosted (local network) or cloud, treated identically. A Tesserae installation may have several.
_Avoid_: Server, backend, account, local/remote mode

**API Key**:
The read-only Karakeep credential belonging to one Karakeep Instance.
_Avoid_: Token, password

**Bookmark**:
Anything saved in Karakeep (a link, a text note, or an image/PDF asset); the core item the widgets display.
_Avoid_: Item, entry, post, link

**Feed**:
An RSS/Atom subscription configured in Karakeep; Karakeep turns each new entry into a Bookmark.
_Avoid_: Subscription, RSS source

**Feed Bookmark**:
A Bookmark that Karakeep created from a Feed entry (as opposed to one the user saved by hand).
_Avoid_: Feed item, article

**Bookmark Type**:
What kind of thing a Bookmark is: Link, Note (text), Image, or PDF.
_Avoid_: Kind, format, media

## Tesserae side

**Source**:
The set of Bookmarks a bookmarks cell draws from: All, Favourites, a List, a Tag, a Feed (or all Feeds), or a Search Query.
_Avoid_: Filter, view, mode

**Widget Family**:
The set of Karakeep widgets published together from this repo, sharing the same configured Karakeep Instances.
_Avoid_: Bundle, plugin pack
