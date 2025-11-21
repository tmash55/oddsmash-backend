from nba_api.stats.endpoints.scheduleleaguev2int import ScheduleLeagueV2Int
import pandas as pd
from pathlib import Path


def map_season_type(label: str) -> str:
    """
    Derive season_type from gameLabel.
    If empty/None => Regular Season.
    Otherwise, try to bucket into Preseason / Play-In / Playoffs / IST.
    """
    if not isinstance(label, str) or label.strip() == "":
        return "Regular Season"

    l = label.lower()
    if "pre" in l:
        return "Preseason"
    if "play-in" in l or "play in" in l:
        return "Play-In"
    if "ist" in l or "in-season" in l or "in season" in l:
        return "In-Season Tournament"
    if "playoffs" in l or "final" in l or "semifinal" in l or "1st rd" in l or "conf" in l or "round" in l:
        return "Playoffs"

    # Fallback: keep the raw label if it's something unexpected
    return label


def fetch_and_build_schedule(season: str = "2025-26", league_id: str = "00") -> pd.DataFrame:
    """
    Call ScheduleLeagueV2Int, map fields into a flat DataFrame that lines up
    with your nba_games_hr table + the extra fields we discussed.
    """
    schedule = ScheduleLeagueV2Int(season=season, league_id=league_id)

    raw = schedule.season_games.get_data_frame()

    # --- Handle broadcaster columns safely ---
    natl_display = (
        raw["nationalTvBroadcasters_0_broadcasterDisplay"]
        if "nationalTvBroadcasters_0_broadcasterDisplay" in raw.columns
        else pd.Series([None] * len(raw))
    )
    natl_scope = (
        raw["nationalTvBroadcasters_0_broadcasterScope"].fillna("")
        if "nationalTvBroadcasters_0_broadcasterScope" in raw.columns
        else pd.Series([""] * len(raw))
    )

    # --- Derived fields ---
    overtime = raw["gameStatusText"].fillna("").str.contains("Final/OT", case=False)

    neutral_site = (
        raw["isNeutral"].fillna(False)
        | raw["seriesText"].fillna("").str.contains("Neutral", case=False)
    )

    season_type = raw["gameLabel"].apply(map_season_type)

    # --- Build final DataFrame ---
    df = pd.DataFrame(
        {
            # Core identifiers / season info
            "game_id": raw["gameId"].astype("int64"),
            "season": raw["seasonYear"],
            "season_type": season_type,

            # NEW FIELD (requested)
            "game_status_code": pd.to_numeric(raw["gameStatus"], errors="coerce").astype("Int64"),


            # Date + week info
            "game_date": pd.to_datetime(raw["gameDate"]).dt.date,
            "day": raw["day"],
            "month_num": raw["monthNum"],
            "week_number": raw["weekNumber"],
            "week_name": raw["weekName"],
            "series_text": raw["seriesText"],

            # Teams
            "home_team_id": raw["homeTeam_teamId"].astype("int64"),
            "home_team_name": raw["homeTeam_teamName"],
            "home_team_city": raw["homeTeam_teamCity"],
            "home_team_tricode": raw["homeTeam_teamTricode"],
            "away_team_id": raw["awayTeam_teamId"].astype("int64"),
            "away_team_name": raw["awayTeam_teamName"],
            "away_team_city": raw["awayTeam_teamCity"],
            "away_team_tricode": raw["awayTeam_teamTricode"],

            # Scores / status
            "home_team_score": raw["homeTeam_score"],
            "away_team_score": raw["awayTeam_score"],
            "overtime": overtime,
            "game_status": raw["gameStatusText"],

            # Venue
            "venue_name": raw["arenaName"],
            "venue_city": raw["arenaCity"],
            "venue_state": raw["arenaState"],

            # National TV / primetime
            "national_broadcast": natl_display,
            "is_primetime": natl_scope.str.lower().eq("natl"),

            # Neutral site
            "neutral_site": neutral_site,
        }
    )

    return df


def export_schedule_to_csv(
    season: str = "2025-26",
    league_id: str = "00",
    out_path: str = "nba_schedule_2025_26.csv",
) -> None:
    df = fetch_and_build_schedule(season=season, league_id=league_id)
    out_path = Path(out_path)
    df.to_csv(out_path, index=False)
    print(f"Saved {len(df)} games to {out_path.resolve()}")


if __name__ == "__main__":
    export_schedule_to_csv(season="2025-26", out_path="nba_schedule_2025_26_test.csv")
