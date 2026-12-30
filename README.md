# NL Supermarket Catalog

A Home Assistant integration that puts products of Albert Heijn, Jumbo and Plus in the catalogs of
[Shopping List Catalog](https://github.com/eyalgal/ha-shopping-list-catalog). You manage the categories and
products in Home Assistant, and the integration updates them automatically.

This project is not affiliated with or endorsed by these supermarkets. The product data comes from the unofficial
project [Checkjebon](https://github.com/supermarkt/checkjebon) (MIT license).

## Requirements

- Home Assistant 2026.10 or later
- [Shopping List Card](https://github.com/eyalgal/ha-shopping-list-card)
- [Shopping List Catalog](https://github.com/eyalgal/ha-shopping-list-catalog)

## Install the integration

1. Open the Marketplace (HACS) in Home Assistant.
2. Add `https://github.com/beschoenen/ha-nl-supermarket-catalog` as a custom repository of the type **Integration**.
3. Download **NL Supermarket Catalog**.

A first installation does not need a restart in Home Assistant 2026.12.3 or later. If Home Assistant asks for a
restart, restart it. An update of the integration to a new version always needs a restart. Changes to
supermarkets, tiles and products never need a restart.

## Add a supermarket

1. Go to **Settings > Devices & services > Add integration > NL Supermarket Catalog**.
2. Select the supermarket.
3. Select the catalog file and the update interval, from 1 to 30 days.
4. If the file already has tiles with products of this supermarket, select whether to import them.
5. Clear the check boxes of the standard tiles that you do not want.

The standard tiles are common groceries, such as milk, bread and coffee. Their names are in Dutch. Each tile follows a
search and shows a maximum of 6 products. The dialog does not show tiles that the file already has, or tiles without
products in the supermarket.

Each supermarket has its own catalog file.

If Shopping List Catalog does not use the file yet:

1. Go to **Settings > Devices & services > Add integration > Shopping List Catalog**.
2. Select **Existing JSON file**.
3. Enter the path of the catalog file, for example `shopping_catalogs/jumbo.json`. To copy the path, use the last step
   of the setup, or the **Catalog file** sensor on the device page of the supermarket.
4. Add a Shopping List Card for the new catalog to your dashboard.

## Add a tile

A tile is one button on the card. Its products are the choices behind the button.

1. Open the page of the **NL Supermarket Catalog** integration.
2. Select **Add tile** for the supermarket.
3. Select a category, or type a new category.
4. Enter the name of the tile and a search.
5. Select how the tile gets its products.

| Option | Result |
|---|---|
| Keep the products that I tick | The tile keeps your products. You get a repair notice when the supermarket no longer lists a product. |
| Follow the search | The tile shows the first matches, shortest names first. Each update adds new matches and removes old ones. |

To change the order of ticked products, select **Change the order in the next step** below the products. Then drag the
products into the correct order.

The card shows a change within approximately 30 seconds.

### Search

| Syntax | Meaning |
|---|---|
| `word` | The product name must contain this word. |
| `-word` | The product name must not contain this word. |
| `*` | Any letters. `*brood` finds "Stokbrood". |
| `a \| b` | The product name matches search a or search b. |

## Automatic updates

- The integration checks for new product data after the interval that you set. A restart does not reset the interval.
- To check immediately, press the **Update now** button.
- If a download fails or is not complete, the catalog does not change. The integration tries again after 6 hours.
- If the product data is older than 14 days, you get a repair notice.

All supermarkets are in one file of approximately 10 MB. The integration downloads it only when it has changed.

## What the integration changes in the catalog file

- It changes only its own tiles. Other tiles stay as they are.
- It keeps images, icons, colors and extra variants that you add with the card.
- It makes a backup, `<file>.supermarket.bak`, before each change.
- If you remove a supermarket, the catalog file stays.

Change the name, category and products of a tile in this integration, not in the card. If you rename one of its tiles in
the card, the tile comes back with its old name at the next update.

A size is shown in brackets, for example `Halfvolle melk [1 l]`. Shopping List Catalog reads a size without brackets at
the end of a name as a quantity.

## Privacy

The integration sends requests to `raw.githubusercontent.com` and `api.github.com` only. It does not send your shopping
list, your tiles or your searches.

## Development

```shell
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/pytest
.venv/bin/ruff check .
```
