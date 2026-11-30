# cyber-monday-scuba-deal-checker
Scrapes Cyber Monday scuba gear prices across several dive shops and checks whether each discount is real, meaning it is actually the best price and not just a marketing gimmick. Built for Cyber Monday 2026, but it can be re-run for any future sale.

## What it does

- Collects sale price and original price from multiple shops
- Shows only deals over 5% off and excludes casual apparel (socks, headbands, t-shirts)
- Compares each item to the same item at other shops, even ones with no sale
- Marks each deal as **BEST PRICE** or **NOT BEST PRICE**, with a link to the cheaper shop
- Saves daily prices to build a 30-day price history

## Using it beyond Cyber Monday

The main check works the day you run it: it compares each deal to the same item at other shops. Run it again before and after any sale (Black Friday, Prime Day, end of season) to see which deals hold up.

If you run it daily, it saves each day's prices to a local history file. Over time, it can also tell whether the "original price" was ever really charged in the last 30 days.

Experimental: to try backfilling about 30 days of past prices from the Internet Archive's Wayback Machine, run:

```
python3 scraper_v2.py --wayback
```

Archive coverage is sparse, so treat this as a bonus. It is not needed for the Cyber Monday comparison.

## How to run

1. Install Python 3.9 or newer
2. Install the dependencies (command for mac):

```
pip3 install requests beautifulsoup4
```

3. Run the scraper (command for mac):

```
python3 scraper_v2.py
```

4. Open `report.html` in your browser

## Screenshot

![Report screenshot](Screenshot%20report.png)

## Built with Claude

**What I did:** Defined the problem, chose the checks and shops, reviewed and redirected the output over several rounds.

**What Claude did:** Wrote the Python scraper, the price-history database, the cross-shop matching and the report page, and tested the logic on sample data.

## Known limits

- Matching across shops uses barcodes when available, otherwise similar titles, so "possible match" results should be verified
- The 30-day check gets stronger as the script runs daily and collects history
