# py-LAMP 1.1

Portable Apache, PHP, MariaDB, MySQL, Redis and Mailpit for the
[py-PortaPack](https://pyportapack.github.io/) suite. · [Versione italiana](README.md)

## What it does

- Runs a web server on your PC, even from a USB stick, with nothing to install
  and no administrator rights. It only answers this PC (`127.0.0.1`).
- Each site has its own address, `http://name.localhost`, without touching the
  Windows hosts file; tick a box and it becomes `https://`.
- **Each site has its own PHP version and SQL engine**, and different versions
  run together. Change them in the site list; if a version is missing, py-LAMP
  asks whether to install it.
- **Mailpit** catches the mail sent by all sites and shows it in the browser: no
  message is really delivered.
- **Redis** and **opcache** are ready for sites that need speed.
- Imports sites from **Laragon 6**, **Laragon 8** and **XAMPP** by copying them:
  nothing changes in the source folder. A Laravel site for MySQL or MariaDB that
  comes without its database gets a new one, already set in `.env`.
- Creates new sites **ready to use**: WordPress, Joomla, Moodle, e107, phpBB,
  MediaWiki and Laravel; or empty, empty with a database, from an archive (zip, tgz, 7z) or a folder.
  Each program is an INI file: to add one, create another in
  `User\LAMP\recipes`; `LEGGIMI.txt` there (Italian) explains the format.

- **Duplicates** and **renames** a site: files, data, database and address.
- **Backs up a site** to a zip with its files, data and database, and restores it.

py-LAMP manages servers and sites. Editor, Git, database client and file
transfer are left to the other programs of the suite, such as py-VSCodium,
py-Git, py-HeidiSQL and py-WinSCP.

## Versions

| | Included | One click to install |
|---|---|---|
| Apache | 2.4 | |
| PHP | 8.4 | 5.6 to 8.6 |
| MariaDB | 11.8 | 10.11, 11.4, 12.3 and 13.1 |
| MySQL | | 8.0, 8.4 and 9.7 |
| Mailpit | 1.35 | |
| Redis | 8.12, with the extension for PHP 7.4 to 8.6 | |

Extra versions come from the official sites and are checked against their
SHA-256 digest. PHP older than 7.4 cannot connect to MySQL 8.4 or later: py-LAMP
says so and changes nothing.

## How to use it

1. Start `py-LAMP.exe` and press **Start the servers**.
2. **New site** or **Import**.
3. **Open** shows the site in the browser. The `⋯` button has the folder, the
   terminal, the database details, HTTPS, duplicate, rename, backup and deletion;
   sites with a `composer.json` also get `composer install` and `composer update`,
   Laravel sites **Create the tables**.
   If the `vendor` folder of a site is missing, **Install** replaces **Open**.

Closing the window hides it and the servers keep running: the icon near the
clock stops them and exits. Use **Exit** before removing the USB stick.

If port 80 or 3306 is busy, py-LAMP tells you which program uses it and suggests
another one.

### Mailpit and Redis

Turn them on and off with their checkbox, next to the servers or in the menu of
the icon near the clock. **Open Mailpit** shows the messages received.

While Mailpit is on it catches the mail of PHP (`mail()`), WordPress and
Laravel, even if the site is set to use another SMTP server; the same goes for
Moodle sites created by py-LAMP. Other programs with their own SMTP server must
be pointed to `127.0.0.1`, port `1025`, no password. A Laravel site with a
cached configuration (`config:cache`) uses that one.

Redis answers at `127.0.0.1`, port `6379`, and all sites share it: give each site
its own prefix. Sites receive the address and port in the `REDIS_HOST` and
`REDIS_PORT` variables.

### The first visit is slower

PHP compiles the pages the first time and then reuses them, even after the
servers restart. Large programs such as Moodle can take several seconds on the
first visit.

### Importing from Laragon or XAMPP

Close Laragon or XAMPP, choose its folder and pick the sites. For each one the
files and the database are copied, the addresses are updated in the copy and the
table rows are compared with the source. If one site fails, the others go on.
In WordPress sites the paths of the old folder left in the database are fixed too.

An imported or restored WordPress **does not update by itself**: it stays at its
version until you update it from its dashboard. To change that use **Automatic
updates** in the `⋯` menu. The site files do not change.

### New sites, ready to use

With **Create it ready to use** py-LAMP also goes through the initial setup: the
site opens straight away, in the language you choose. The first login is user
`admin` with the database password. **Open the dashboard**, in the `⋯` menu, goes
to the login page. **Options** has the starting values; in
`User\LAMP\py-LAMP.ini`, section `[Options]`, they are `Unattended`, `SiteLanguage`
(for instance `it`; empty: English), `AdminUser` and `AdminEmail` (empty:
`admin@<site>.localhost`).

If something fails, py-LAMP says so and the site stays: finish in the browser
with the program's own setup.

- **Moodle**: besides the latest LTS there are 4.5 LTS, 4.1 LTS and 4.0.5, the
  steps to upgrade an old site. **Laravel**: the latest, 12 and 10. py-LAMP
  suggests another PHP when needed. Moodle 4.0.5 and 4.1 and Laravel 10 no longer
  get fixes: only for tests on this PC.
- **phpBB** in Italian: download the translation from phpbb.com and put it,
  without extracting it, in `User\LAMP\recipes` as `phpbb-it.zip`. Otherwise the
  forum is in English.
- Joomla, Moodle, MediaWiki and the programs downloaded with Composer are the
  slowest: creating them can take several minutes.

### Databases and passwords

The database of a site has the name of the site, and a user with the same name
can do anything, but only on that database. The same goes for imported sites:
name, user and password are updated in the copy. If the name is taken it becomes
`name-1`; user names stop at 32 characters.

The default password is `1Pa$$w0rd`, the same for all sites: the databases
only answer to this PC. **Options** lets you choose another one, used for the
sites created or imported from then on. To change it for a single site use
py-HeidiSQL (user `root`, no password), then write it in the configuration file
of the site.

### HTTPS

**Use HTTPS**, in the `⋯` menu, moves a site to `https://name.localhost`: the
addresses inside the site change too, and whoever opens the `http://` one gets to
the new one. Untick it and everything goes back. The port is 443; you can change
it in the Options, and it is only open if a site uses it.

The browser warns that the site is not secure until Windows recognises the
py-LAMP certificate: do it from the Options, with **Make Windows recognise the
certificate**, without administrator rights; the same button removes it. It is
valid for the Windows user who does it: on another PC repeat it, and on a PC that
is not yours remove it before you leave. Each suite makes its own certificate, in
`User\LAMP\cert`, only valid for `.localhost` addresses: it cannot be used to
imitate an Internet site.

### Duplicate and rename

**Duplicate** makes an independent copy of the site, with another name: the
original does not change. **Rename** changes the address, the folder, the
database and its user; if something fails the site stays as it was. In a site
with several databases only the main one is copied or renamed. In MediaWiki the
addresses written in the pages stay as they were.

### Backup, restore, delete

**Site backup**, in the `⋯` menu, creates a zip with the files
(`www`), the data (`data`), the database (`db`) and the PHP and SQL versions. **Restore
site from backup**, next to **Import**, brings it back: it can have another name, and
the addresses are updated. The zip also holds the configuration of the site with
its passwords: do not give it to anyone who should not see them. The first time
`Documents\LAMP` is suggested, then the last folder used.

**Delete** asks whether to back up first, and deletes nothing if the backup
fails. Then it moves files and data to the Recycle Bin. The database is deleted only
if you tick its box, and only a backup can bring it back. If another program is
using the site folder, py-LAMP names it and deletes nothing.

### Terminal

**Open a terminal** opens Git Bash from py-Git in the site folder, with the
site's PHP, Composer and database client ready; Node too, if the suite has
py-NodeJS.

## Where the data is

| Folder in `py-PortaPack` | Contents |
|---|---|
| `Bin\LAMP` | program, included and downloaded versions |
| `User\LAMP` | settings, logs |
| `User\LAMP\www\<site>` | site files |
| `User\LAMP\data\<site>` | data a program keeps outside the site, like Moodle |
| `User\LAMP\db\<engine>\<site>` | databases |
| `User\LAMP\cert` | the HTTPS certificates: do not give them to anyone |
| `User\LAMP\mailpit`, `redis` | received messages and Redis data |
| `User\LAMP\cache` | compiled PHP: can be deleted while the servers are stopped |
| `User\LAMP\recipes` | recipes you add for new sites |

An update only replaces the package files in `Bin\LAMP`: downloaded versions,
sites and databases stay.

## Limits of 1.1

- It is for working on your own PC, not for publishing sites: no network access.
- Sites that must be built (Jekyll, npm...) can be imported, but building them is
  up to their own tools.
- Browsers recognise `name.localhost` addresses. A program that does not can use
  `127.0.0.1` with the `Host` header.

## Building

The source is in `py-LAMP\source\` of
[py-Software](https://github.com/pyportapack/py-Software). There `build.bat`, with
64-bit Python 3.14, prepares the `LAMP` folder; the official zips
to download and their digests are in `tools\bin.ini`. Tests: `python -m unittest`.
The launcher is built separately, like the others in py-Software.

## Licence

GNU GPL v3 or later. By Daniele Lolli (UncleDan) feat. Claude Code. The bundled
programs have their own licences: see [LICENZE.txt](LICENZE.txt). py-LAMP is not
a product of Laragon or XAMPP.
