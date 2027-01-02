# Ghi chú luật combat AniGame

Nguồn: note cộng đồng do chủ repo sưu tầm (2026-12-22, không rõ ngày viết gốc) và
tài liệu chính thức anigame.gg. Khi hai nguồn lệch nhau, ưu tiên tài liệu chính thức,
rồi đến log trận thật.

Trạng thái: **[OK]** khớp tài liệu chính thức · **[LOG]** khớp log trận thật · **[NOTE]** chỉ có trong note, chờ log ·
**[USER]** chủ repo xác nhận từ kinh nghiệm chơi ·
**[?]** chưa biết.

## Hệ (element)

- [OK] `mult = 1 + tổng(quan hệ từng cặp) / (số card công * số card thủ)`
- [OK] Khắc +0.5, bị khắc -0.5, cùng hệ -0.25 (trừ Neutral, Null). Light/Dark khắc nhau hai chiều.
- [OK] Thủ là Null: Neutral đánh x1.15, hệ khác (kể cả Null) x0.85. Tính theo tỉ lệ card Null
  bên thủ và nhân chồng lên bảng hệ.
- [LOG] Hệ số cuối làm tròn 2 chữ số trước khi nhân: 1 + 0.5/3 thành 1.17, 1 - 0.5/3 thành 0.83.
- [LOG] Làm tròn bảng hệ trước, rồi mới nhân phần Null: Grass đánh Fire/Fire/Null = 0.67 * 0.95.
- [?] Tag 4 card có thể ra 1.125 / 0.875: chưa biết làm tròn lên hay xuống.
- [OK] True damage bỏ qua hệ và Null.

## Đòn đánh thường

- [LOG] `floor(((atk_đầu_trận / def_địch) * (atk / 2.9) + 220000 / def_địch) / 3 * hệ * crit)`
  Khớp từng điểm mọi đòn trong các trận đã ghi (2026-12-22; team 1, 2, 3 card; có khắc hệ, crit, buff và giảm sát thương).
- [LOG] `atk_đầu_trận` là ATK cuối của cả team lúc vào trận, KHÔNG phải base stat của card.
- [LOG] Mọi stat, kể cả HP, nhân 10 khi vào trận.
- [LOG] Stat team = TỔNG các card (1, 2, 3, 4 card).
- [LOG] Crit x1.75. Buff/debuff chỉ đổi `atk`, không đổi `atk_đầu_trận`.
- [LOG] Giảm sát thương nhân thẳng vào cuối, trước khi làm tròn xuống (Berserker 26% là x0.74).
- [LOG] Đánh tối đa 19 round; vừa vào round 20 là hết trận, địch chưa chết thì thua. Trong mỗi round: SPD cao đi trước.

## Trần damage

- [USER] Team người chơi: skill True damage không có trần.
- [USER] Bot/boss: trần 5,000 tính cho MỖI skill gây damage. Đòn thường không có trần (log: 9,433).

## Mana

- [NOTE] `mana = regen * hp_mult + floor(2 * regen / round) * spd_mult`
- [NOTE] `hp_mult = 2 - hp / base_hp`; nếu `hp > base_hp` thì bằng 1.
- [NOTE] `spd_mult = clamp(spd_mình / spd_địch, 1, 1.4)`
- [LOG] Mana tối đa = 100 x số card có talent CHỦ ĐỘNG. Card [PSV] không tính: team 3 card có 1 talent
  chủ động chỉ có 100, team 3 Celestial Blessing có 300. Celestial Blessing nâng tiếp, trần 500.
- [LOG] So từng round tung chiêu: 10/14 trận khớp hết. 4 trận còn lại có vài lần tung chiêu lệch 1 round, đều là
  những lần không gây hiệu ứng (hồi 0 HP, Trick Room thất bại, Silence bị Recoil chặn). Đã thử hàng nghìn biến thể
  công thức, chưa có bản nào khớp cả 14 trận.
- [LOG] Tin nhắn không ghi số mana, chỉ có thanh 10 vạch.
- [LOG] `regen` = 15.5 theo công thức trên khi đánh; bị đánh nhận một nửa. Engine tái hiện đúng 14 trận (206 đòn).
  Dò từ 5 trận đầu, rồi đoán đúng luôn 7/8 trận mới. Mọi giá trị 15.1-15.9 đều khớp mọi trận.
  Với team 1 talent chủ động và luật round 1: khớp 63/68 mốc thanh mana, còn lại lệch 1 vạch.
- [LOG] Các mức giảm hồi mana CỘNG với nhau: Recoil 27% + Restricted Instinct 20% = còn 53% (trận thứ 8 ở trên).
- [LOG] Lượng hồi nhân theo số talent chủ động n: 1, 1.5, 2 cho n = 1, 2, 3, tức `(n + 1) / 2`.
  Mỗi n = 2 và n = 3 mới có 1 đội hình. Gộp mọi trận: khớp 113/132 mốc, còn lại lệch khoảng 1 vạch.
- [?] n = 4: suy ra 2.5, mana tối đa 400. Chờ log tag.
- [LOG] Mỗi lần cast tốn 100. Các talent chủ động cast LẦN LƯỢT theo thứ tự ô, nhớ lượt giữa các round:
  ô 1, ô 3, ô 1, ô 3. Đủ 200 thì cast 2 cái trong một lượt.
- [USER][LOG] Đòn đánh đầu tiên ở round 1 luôn cho đủ mana để dùng talent của card chủ động đầu tiên (100).
- [USER] HP thấp thì hồi mana nhanh hơn. Mức chính xác chưa rõ, chủ repo đang tìm; note có `hp_mult` ở trên.
- [LOG] Nhận mana cả khi đánh lẫn khi bị đánh. [USER] Né đòn thì bên né không nhận mana (log có 1 lần, khớp). Đầy 100 thì cast ở đầu lượt mình; Trick Room thất bại vẫn mất mana.

## Buff và giới hạn

- [LOG] Quy tắc chung: `stat += floor(floor(buff * gốc) * min(1, gốc / hiện_tại))`, gốc là stat đầu trận.
  Khớp từng điểm 5/5 chuỗi stat.
  Stat đang thấp hơn gốc (bị Trick Room, debuff) thì cộng đủ `buff * gốc`, không giảm.
- [LOG] Khi stat trên gốc, tương đương: `m = m + buff / m`. Berserker UR (bản DEF): 1.60, 1.975, 2.279, 2.542, 2.778, 2.994.
- [LOG] Berserker cộng thêm mỗi lượt khi máu còn thấp; phần giảm sát thương chỉ một lần.
- [LOG] Ngưỡng "máu thấp": có tác dụng ở 40.1%, không ở 46.7%.
- [LOG] Rising Resolve 14% cũng theo quy tắc này cho ATK/DEF/SPD.
  Riêng max HP nhân thẳng x1.14 mỗi lần; HP hiện tại không tăng theo.
- [LOG] Rising Resolve cộng mỗi lượt khi (HP HIỆN TẠI + ATK + DEF + SPD) thấp hơn địch. Khớp 9/9 lượt của boss.
- [?] Quy tắc này có áp dụng cho mọi buff không.
- [NOTE] Trần: crit 100%, lifesteal 150%, né 75%, Poison 35%. Burn: note tự mâu thuẫn (290% / không trần).
- [NOTE] Mặc định: crit 5%, né 1%, kháng 15% (poison, burn, stun, freeze, restricted instinct).
- [NOTE] Recoil chặn Blaze, Poison, Freeze, Time Bomb, Paralysis, nhưng không gỡ phần giảm ATK/DEF.
  Không ảnh hưởng buff.
- [NOTE] Paralysis 1 lần mỗi lượt. Regeneration 7.5% HP mỗi stack, tối đa 3 stack.

## Talent có công thức riêng

- [NOTE] Dexterity Drive (stat không nhân 10): `spd * mult * 10 + 5 * max(0, spd - spd_địch)`.
  Note ghi SR 9%, tức gốc 5%; trang chính thức hiện ghi gốc 8%, nên hệ số đã đổi.
- [NOTE] Trick Room (ATK): `atk = (atk_địch - atk) * mult + atk`, SR mult = 1.08.
  `base_atk` giữ nguyên nên card ATK gốc thấp cướp nhiều mà đánh vẫn yếu.

- [LOG] Trick Room dùng ATK hiện tại hai bên, UR mult = 1.2, địch mất đúng lượng mình nhận. ATK mình cao hơn thì thất bại.
- [LOG] Trick Room DEF: cùng công thức với bản ATK (UR 1.2).
- [LOG] Trick Room không kéo phần stat lâu dài của địch xuống dưới 15% stat đầu trận; mình vẫn nhận đủ 120% / 108%
  chênh lệch. Buff tạm (Yin, Yang, stack Divine Blessing) nằm riêng bên trên mức sàn đó: World-Ender còn 90% = 15% + 75% Yin,
  Salvation còn 40% = 15% + 25%, hết buff thì về đúng 15%. Khớp 3/3 lần trong Breach, và 15/15 trận ghi được
  (`/dg` chưa lần nào chạm sàn, nên trước đây tưởng `/dg` không có sàn).
- [LOG] Trick Room có giảm stat của cả Herald Of Damnation (tester, 2027-01-02).
- [LOG] Divine Blessing UR: lượt đầu cộng vĩnh viễn 20% ATK/DEF/SPD, và thêm 25% trong 5 lượt của mình (mất khi tới lượt ở R6).
  Cả hai đều tính theo stat trước khi cast nên cộng đủ: 24,130 -> 34,988 (trận Salvation 2027-01-02, 32/32 đòn khớp).
- [LOG] Yin Yang UR: Yang +75% DEF và hồi 8%; Yin +75% ATK trong 1 lượt, cộng vĩnh viễn +10% ATK và SPD.
  Hai phần ATK đều tính theo ATK trước khi cast.
- [LOG] Arcane Affinity: khuếch đại khoảng cách tới 1.0 của hệ số hệ, cho CẢ HAI team, tính trước khi làm tròn.
  UR 34%: 1.5 -> 1.67, 0.5 -> 0.33. SR 30%: 1.65, 0.35. Bật ở lượt đầu của team có Arcane. Reversion không xóa.
  Mỗi round: floor(6% UR / 5% SR max HP địch) x hệ số hệ đã khuếch đại, theo hệ của card.
- [LOG] Undying Will: chết thì bất tử tới lượt hành động của mình, rồi mới hồi 20% max HP (UR), sau đó dùng skill và
  đánh như thường. +40% chỉ áp dụng cho đòn thường; Brutality và Final Verdict không được cộng.
- [USER] Trong lúc bất tử, ăn thêm đòn nữa cũng không chết (chưa có log cho đúng tình huống này).
- [LOG] Brutality SR: round 3, 6, 9... đánh floor(59% x tổng damage đã nhận), hồi 20%. Tính đủ cả đòn gây chết,
  gồm phần damage vượt quá HP còn lại. Không bị trần.
- [LOG] Phần -12% của Final Verdict bám theo stat suốt trận, không phải trừ một lần: Damnation 20,020 bị Trick Room 7,869
  còn (20,020 - 7,869) x 0.88 = 10,693.
- [LOG] Final Verdict UR: so stat lúc đầu trận; mỗi stat địch cao hơn = 1 counter và giảm stat đó 12% (kể cả HP).
  Cast ở round 1 thì nổ ở round 4: 20% max HP (đã giảm) x số counter. Đủ 4 counter = 19,557 trên boss 27,780 HP.
- [LOG] Recoil: 3% max HP ở cuối lượt của địch, SR cũng 3%. Hồi mana cả hai bên giảm 27% (SR).
- [LOG] Silence của Restricted Instinct không chặn được skill nào của team có Recoil; phần giảm mana vẫn dính.
- [LOG] Reversion đưa stat về gốc nhưng buff tạm đang chạy vẫn còn (Salvation giữ +25%, mất phần +20%).
- [LOG] Reversion UR: HP dưới 40% khi tới lượt mình (40.05% chưa bật, 39.96% bật). HP và stat cả hai bên về đầu
  trận, rồi team mình +24% DEF/SPD. Chạy theo thứ tự ô, nên damage của card đứng trước nó bị xóa. Trick Room cast
  cùng lượt chạy SAU Reversion nên giữ được tác dụng.
- [LOG] Life Sap: % max HP địch mỗi lượt, không chịu ảnh hưởng hệ; hồi 160%. Hai bản cùng talent chạy riêng, cộng đủ.
- [LOG] Regeneration: cast hồi 7.5% max HP và thêm 1 stack, mỗi lượt hồi 7.5% mỗi stack (tối đa 3).
- [LOG] Regeneration tính theo max HP hiện tại, nên mạnh lên cùng Rising Resolve.
- [LOG] Elemental Drain UR: (10% + 6% x số hệ khác nhau trong trận) max HP địch, hồi 40%. Đánh 8,190, vượt 5,000.
- [LOG] Blood Surge UR: lifesteal 90% damage đòn thường, kể cả crit.

## Stat của card

- [LOG] Nhân tiếp familiarity (F1/F2/F3 = 2/4/6%, Holo = 12%) và bonus clan từng stat, rồi mới làm tròn xuống.
  Khớp 12/12 tổng stat của 3 đội trong log với bonus clan HP 14 / ATK 13 / DEF 14 / SPD 12.
- [LOG] SR cấp 50 dùng rarity x1.8, UR cấp 60 dùng x2.0.
- [LOG] `floor(base * rarity * (1 + level * 0.005) * evo * asc)`, làm tròn XUỐNG. Khớp 12/12 stat của 2B
  (suy ngược base 80/97/66/82) với Common x1.2, Rare x1.6.

## Clan Breach (code: `breach.py`)

- [OK] Độ khó (stat địch / đóng góp): Easy 70% / 85%, Medium 100% / 100%, Hard 125% / 110%, Impossible 150% / 125%.
- [OK] Tag: lấy 2 card đầu của team Breach mỗi người, địch +30% stat, mỗi người nhận x1.125 credit.
- [USER] Stat boss theo phase, tính từ level `/dg` trong `Commands/breach.py`, so với boss lv1400:
  Docile 0.9, Chaos 1.0, Enraged 1.2, Collapse 0.5. Herald gốc lv900.
- [LOG] Độ khó và phase nhân vào stat GỐC của địch, làm tròn rồi mới tính cấp/evo/sao: Herald 90 x 1.5 = 135 -> 24,130;
  90 x 1.25 = 112.5 -> 112 -> 20,020 (đúng .5 thì về số chẵn, như `round` của Python).
  [?] World-Ender Akutarou khớp cả 4 stat nếu gốc là 79/99/79/82 (chưa thấy stat gốc trong game).
- [OK] Salvation (Light): Divine Blessing. Damnation (Dark): Restricted Instinct. Base stat đều 90/90/90/90.
  Hệ của herald đổi theo từng kỳ.
- [OK] Hạ hết thanh máu trận của herald: +1 stack mỗi lượt đánh, tối đa 20, mỗi stack +0.25% damage lên World-Ender.
- [USER][LOG] Credit tính trên cả hai thanh máu của boss (thanh thường và thanh zombie bằng nhau), theo phần đã mất ở cuối
  trận: đánh dư không được thêm, phần boss đã hồi bị trừ. Mỗi thanh đầy = 7,500, thanh zombie nhân thêm bonus khi hạ hết, rồi nhân
  độ khó và Tag. Trận 2027-01-02: (7,500 + 9,000) x 1.25 x 1.125 = 23,203 mỗi người, khớp.
- [USER][LOG] Bonus "Annihilation" của thanh zombie: bắt đầu x1.5, mỗi round giảm 0.05. Xong ở round 6 là x1.20, khớp log.
- [?] Bonus không xuống dưới x1.0 (từ round 10). Hạ dở thanh zombie: suy ra theo tỉ lệ, không có bonus.
- [USER] Tag: 2 card của người mời xếp trước.
- [USER] Chaos: boss đổi hệ mỗi 20 phút, nên lệnh hỏi hệ hiện tại của boss để tính element multiplier.
- [USER] Gambit (chỉ ở phase Gambit, boss còn 40% tới 20% HP), chọn ngẫu nhiên một:
  Inversion (ATK/DEF, HP/SPD hoặc cả hai đổi chỗ), Attrition (-30% max HP, +20% DEF), Doppelganger (boss có bản sao
  card mạnh nhất của mình), Reckoning (+15% ATK, +20% damage gây ra, +25% damage nhận), Atrophy (hồi mana và hồi máu
  cả hai bên -50%), Lone Champion (một card ra trận, theo rarity/level/evo/ascension của boss).
- [USER] Mọi Gambit áp lên team của mình, cả phần lợi lẫn phần hại (Atrophy ghi rõ là cả hai bên).
- [USER] Doppelganger: boss dùng thêm talent của card có power cao nhất bên mình, song song với talent gốc.
- [USER] Lone Champion: card có power cao nhất ra trận, không đánh Tag được.
- [?] Power = tổng 4 stat. Talent bị copy tính theo rarity và hệ của boss, dùng chung thanh mana với talent gốc.
- [LOG] Đòn bị khiên chặn in ra "X attacks Y!", không có số damage. 3 khiên của Salvation mất đúng ở 3 đòn đầu.
- [USER] Mỗi khiên chặn một lần nhận damage, giữ tới khi bị phá chứ không hết theo lượt.
- [USER] Herald bắt đầu trận với 3 khiên. Curse và Blessing được bốc một lần cho mỗi World-Ender.
- [USER] Curse (mọi trận Breach khi Damnation còn sống): Mana Drought (hồi mana -60%), Silence (câm 2 lượt đầu),
  Mortal Wound (hồi máu -75%), Exposure (damage nhận +30%), Mirage Veil (địch có 35% né).
- [USER] Blessing (12 giờ sau khi hạ Salvation): Valor (ATK, DEF +20%), Flow (hồi mana, SPD +20%), Vitality (max HP +30%),
  Divine Shield (1 khiên), Crimson Grace (15% lifesteal và spellvamp).
- [OK] Stack herald nhân vào phần credit của riêng từng người khi Tag, nên engine nhân vào credit, không nhân vào trận.
- [?] Mức +/-% hồi mana cộng dồn với nhau.
- [?] Blessing coi như stat gốc của team, nên talent tính theo stat gốc cũng được lợi.

- [LOG] Zombie Mode (1 trận, khớp mọi đòn): hết thanh đầu, boss sống lại một lần với đầy máu, ATK +50%, DEF -25% stat gốc,
  và mất 15% max HP ở cuối mỗi round, tính cả round vừa sống lại. Damage dư của đòn hạ thanh đầu không chuyển sang.
- [LOG] Phần DEF -25% không còn ở lượt kế của boss (0 rồi lên 32,526 = 5,421 + Yang). [?] Có thật luôn chỉ kéo dài 1 lượt không.
- [USER] Herald không có thanh zombie.

## Giả định trong `talents.py` cần log để kiểm chứng

- [?] Silence của Restricted Instinct: mỗi lần cast thêm 1 stack = 1 lượt câm, tối đa 3. Mô tả gốc: "Inflicts a stack of
  Silence on enemy familiars for up to 3 turns". Câm 3 lượt mỗi lần cast thì Damnation câm team gần cả trận, trái với lời
  tester là Trick Room có giảm được stat của nó. Cả 3 log có chiêu này đều là team có Recoil (chặn câm).
- [?] Silence chặn cả talent chủ động lẫn [PSV]. Undying Will vẫn cứu được.
- [?] Stun: mất cả lượt, kể cả [PSV]; hồi máu Regeneration và damage theo lượt vẫn chạy.
- [?] Mọi trạng thái gây damage (Poison, Burn, Time Bomb) tính ở cuối lượt của bên dính, giống Recoil.
- [?] Poison: (5% + 5% mỗi stack) max HP, trần 35%. Burn: 10% max HP mỗi stack.
- [?] "Giảm damage nhận" áp dụng cho đòn thường và skill thường, không áp dụng cho True damage.
- [USER] "Tăng damage gây ra" của Undying Will áp dụng cho đòn thường và skill, kể cả skill True như Elemental Drain.
- [USER] Lucky Coin và Unlucky Coin: lượng stat của mặt coin cũng được nhân theo bonus này.
- [USER] Reflector và Recoil không được tăng.
- [USER][LOG] Brutality và Final Verdict không được tăng: sau khi hồi sinh vẫn 8,262 (59% damage đã tích) và
  19,557 (80% max HP).
- [USER] Devour không được tăng.
- [?] Poison, Burn, Time Bomb: hiện tính là có. Không cần kiểm chứng, chủ repo nói không ai dùng.
- [USER] Omniscient Hack tăng damage theo đúng cơ chế của Undying Will (cùng danh sách được tăng và không được tăng).
- [?] Có cả hai thì nhân với nhau (1.4 x 1.3). Offensive Stance và Divine Fortune cũng tính theo cơ chế này.
- [?] Lucky Coin / Unlucky Coin: số xúc xắc nhân thêm 10 theo thang trong trận.
- [?] Devour: phần tăng theo chênh lệch base HP chưa có công thức. Miracle Injection: mỗi stat nhận đủ x2.

## Tin nhắn trận đấu

- [LOG] `narrator.py` dựng lại từng câu. So với 15 trận đã ghi (`recorded_lines.json`): 660/670 câu giống hệt, 10 câu lệch
  đều do các lần tung chiêu lệch 1 round ở mục Mana.
- [LOG] Đầu round 20 trận dừng và địch được tính thắng.
- [?] Talent chưa có log thì câu chữ do bot tự ghép từ thay đổi thật trong engine, không phải nguyên văn của game.
