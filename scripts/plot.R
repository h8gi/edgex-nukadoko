#!/usr/bin/env Rscript
# 回収したセンサー測定値 CSV から記事用の図 3 枚を photos/ に出力する。
# 使い方:
#   Rscript scripts/plot.R
#   Rscript scripts/plot.R data/20261215-085819/readings-all.csv

suppressPackageStartupMessages({
  library(tidyverse)
  library(conflicted)
  library(scales)
  library(patchwork)
  library(showtext)
  library(sysfonts)
})

conflicts_prefer(dplyr::filter, dplyr::lag, dplyr::select)

# フォント設定(オフラインでも確実に描画できるよう macOS 標準のヒラギノ角ゴシックを使用)
font_add(
  "jp",
  regular = "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
  bold    = "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc"
)
DPI <- 200
showtext_opts(dpi = DPI)
showtext_auto()

# Okabe-Ito 色覚バリアフリーパレット
PAL <- c(
  "常温側 (4125)" = "#D55E00",
  "冷蔵庫側 (0c73)" = "#0072B2"
)

theme_set(
  theme_minimal(base_size = 12, base_family = "jp") +
    theme(
      plot.title       = element_text(face = "bold", size = 13.5, colour = "#0f172a"),
      plot.subtitle    = element_text(size = 10.5, colour = "#475569", margin = margin(b = 8)),
      plot.caption     = element_text(size = 8.5, colour = "#64748b", margin = margin(t = 6)),
      panel.grid.minor = element_blank(),
      panel.grid.major = element_line(colour = "#e2e8f0", linewidth = 0.45),
      axis.title       = element_text(size = 10.5, colour = "#334155"),
      axis.text        = element_text(size = 9.5, colour = "#334155"),
      legend.position  = "top",
      legend.title     = element_blank(),
      legend.text      = element_text(size = 10.5)
    )
)

args <- commandArgs(trailingOnly = TRUE)
if (length(args) >= 1) {
  csv_path <- args[[1]]
} else {
  candidates <- sort(Sys.glob("data/*/readings-all.csv"))
  if (length(candidates) == 0) stop("data/*/readings-all.csv が見つかりません。")
  csv_path <- tail(candidates, 1)
}
message("読み込み: ", csv_path)

raw <- read_csv(
  csv_path,
  locale = locale(encoding = "UTF-8"),
  col_types = cols(
    iso_time          = col_character(),
    epoch_sec         = col_double(),
    device            = col_character(),
    label             = col_character(),
    temperature_c     = col_double(),
    humidity_pct      = col_double(),
    battery_pct       = col_double(),
    rssi_dbm          = col_double(),
    cum_degree_hours  = col_double()
  )
)

df <- raw |>
  mutate(
    time_jst = as.POSIXct(epoch_sec, origin = "1970-01-01", tz = "Asia/Tokyo"),
    sensor = case_when(
      device == "switchbot-meter-4125" ~ "常温側 (4125)",
      device == "switchbot-meter-0c73" ~ "冷蔵庫側 (0c73)",
      .default = device
    ) |> factor(levels = c("常温側 (4125)", "冷蔵庫側 (0c73)"))
  ) |>
  filter(!is.na(temperature_c)) |>
  arrange(sensor, time_jst)

dir.create("photos", showWarnings = FALSE)

# ---------------------------------------------------------------------------
# 図 1: 冷蔵庫にセンサーを入れた直後の温度低下と BLE 電波減衰 (RSSI)
# ---------------------------------------------------------------------------
t_fridge_in <- as.POSIXct("2026-12-13 21:00:30", tz = "Asia/Tokyo")
df_ble <- df |>
  filter(
    time_jst >= as.POSIXct("2026-12-13 20:45:00", tz = "Asia/Tokyo"),
    time_jst <= as.POSIXct("2026-12-13 22:30:00", tz = "Asia/Tokyo"),
    !is.na(rssi_dbm)
  )

p1_temp <- ggplot(df_ble, aes(time_jst, temperature_c, colour = sensor)) +
  geom_vline(xintercept = t_fridge_in, linetype = "dashed", colour = "#64748b", linewidth = 0.5) +
  geom_line(linewidth = 0.9) +
  annotate(
    "text",
    x = t_fridge_in + 120, y = 25.5,
    label = "21:00 冷蔵庫へ投入",
    hjust = 0, size = 3.3, family = "jp", colour = "#334155"
  ) +
  scale_colour_manual(values = PAL) +
  scale_x_datetime(date_breaks = "15 min", labels = label_date("%H:%M", tz = "Asia/Tokyo")) +
  scale_y_continuous(limits = c(0, 27), breaks = seq(0, 25, 5), labels = label_number(suffix = "℃")) +
  labs(x = NULL, y = "温度 (℃)")

p1_rssi <- ggplot(df_ble, aes(time_jst, rssi_dbm, colour = sensor)) +
  geom_vline(xintercept = t_fridge_in, linetype = "dashed", colour = "#64748b", linewidth = 0.5) +
  geom_hline(yintercept = -93, linetype = "dotted", colour = "#dc2626", linewidth = 0.5) +
  geom_line(linewidth = 0.75, alpha = 0.9) +
  annotate(
    "text",
    x = as.POSIXct("2026-12-13 20:46:00", tz = "Asia/Tokyo"), y = -91.3,
    label = "受信限界の目安 (約 -93 dBm)",
    hjust = 0, size = 3.1, family = "jp", colour = "#dc2626"
  ) +
  scale_colour_manual(values = PAL) +
  scale_x_datetime(date_breaks = "15 min", labels = label_date("%H:%M", tz = "Asia/Tokyo")) +
  scale_y_continuous(limits = c(-95, -55), breaks = seq(-90, -60, 10), labels = label_number(suffix = " dBm")) +
  labs(x = "時刻 (12/13)", y = "受信強度 RSSI") +
  theme(legend.position = "none")

fig1 <- (p1_temp / p1_rssi) +
  plot_annotation(
    title = "冷蔵庫の金属扉越しでも BLE 温湿度計の電波は届くのか",
    subtitle = "投入後に RSSI は約 15〜20 dB 減衰(-67 → -85 dBm 前後)したが、60 秒周期の記録は欠損ゼロで継続",
    caption = "測定: SwitchBot 防水温湿度計 → Raspberry Pi 5 (bleak) → EdgeX Foundry"
  )

ggsave("photos/graph-01-fridge-ble.png", fig1, width = 8.4, height = 5.8, dpi = DPI, bg = "white")

# ---------------------------------------------------------------------------
# 図 2: 実験全体(1 回目: 常温 10h / 2 回目: 冷蔵 21.5h)の温度推移タイムライン
# ---------------------------------------------------------------------------
t1_start <- as.POSIXct("2026-12-13 23:41:00", tz = "Asia/Tokyo")
t1_end   <- as.POSIXct("2026-12-14 09:42:00", tz = "Asia/Tokyo")
t2_start <- as.POSIXct("2026-12-14 11:13:00", tz = "Asia/Tokyo")
t2_end   <- as.POSIXct("2026-12-15 08:45:00", tz = "Asia/Tokyo")

df_exp <- df |>
  filter(
    time_jst >= as.POSIXct("2026-12-13 23:00:00", tz = "Asia/Tokyo"),
    time_jst <= as.POSIXct("2026-12-15 09:15:00", tz = "Asia/Tokyo")
  )

bands <- tibble(
  xmin  = c(t1_start, t2_start),
  xmax  = c(t1_end,   t2_end),
  ymin  = c(-3, -3),
  ymax  = c(27, 27),
  fill  = c("#fed7aa", "#bfdbfe"),
  label = c(
    "1回目: 常温漬け\n(10.0時間 / 平均 22.9℃)",
    "2回目: 冷蔵庫漬け\n(21.5時間 / 平均 3.7℃)"
  ),
  lx = c(t1_start + as.numeric(difftime(t1_end, t1_start, units = "secs")) / 2,
         t2_start + as.numeric(difftime(t2_end, t2_start, units = "secs")) / 2),
  ly = c(16.5, 16.5),
  col = c("#9a3412", "#1e40af")
)

fig2 <- ggplot(df_exp, aes(time_jst, temperature_c, colour = sensor)) +
  geom_rect(
    data = bands,
    aes(xmin = xmin, xmax = xmax, ymin = ymin, ymax = ymax),
    inherit.aes = FALSE,
    fill = bands$fill, alpha = 0.25
  ) +
  geom_hline(yintercept = 0, linetype = "dotted", colour = "#94a3b8", linewidth = 0.45) +
  geom_line(linewidth = 0.8) +
  geom_label(
    data = bands,
    aes(x = lx, y = ly, label = label),
    inherit.aes = FALSE,
    colour = bands$col, fill = "white", linewidth = 0.25,
    family = "jp", size = 3.3, lineheight = 1.15
  ) +
  annotate(
    "text",
    x = as.POSIXct("2026-12-14 02:15:00", tz = "Asia/Tokyo"), y = -2.1,
    label = "冷却周期で一時 -1.0℃ を記録(氷点下の符号ビットも確認)",
    hjust = 0, size = 3.0, family = "jp", colour = "#0072B2"
  ) +
  scale_colour_manual(values = PAL) +
  scale_x_datetime(date_breaks = "4 hours", labels = label_date("%m/%d\n%H:%M", tz = "Asia/Tokyo")) +
  scale_y_continuous(limits = c(-3, 27), breaks = seq(0, 25, 5), labels = label_number(suffix = "℃")) +
  labs(
    title = "2 回の漬け込み実験中の温度推移 (常温 10 時間 vs 冷蔵庫 21.5 時間)",
    subtitle = "常温は 22.9℃ でほぼ一定、冷蔵庫はコンプレッサーの冷却周期で上下しながら平均 3.7℃ で推移",
    x = "日時",
    y = "温度 (℃)",
    caption = "1回目と2回目の間(09:42〜11:13)に糠床を約1時間冷蔵庫で予冷してから2回目を開始"
  )

ggsave("photos/graph-02-experiment-timeline.png", fig2, width = 9.0, height = 5.0, dpi = DPI, bg = "white")

message("出力完了: photos/graph-01-fridge-ble.png, graph-02-experiment-timeline.png")
