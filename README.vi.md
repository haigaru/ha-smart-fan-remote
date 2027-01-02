# Smart Fan Remote

Biến quạt dùng remote hồng ngoại (IR) hoặc sóng radio (RF) thành entity `fan` thật trong Home Assistant, phát lệnh qua Broadlink. Gắn thêm ổ cắm đo điện thì HA biết quạt đang chạy số mấy, kể cả khi có người bấm remote.

[English](README.md)

> **Về dự án này:** Mình là dân tay ngang, không biết code. Mình chỉ nêu ý tưởng từ nhu cầu ở nhà, còn toàn bộ code do [Claude](https://claude.ai) (AI của Anthropic) viết. Bạn dùng thì lưu ý điều này giúp mình. Rất mong được mọi người báo lỗi, góp ý và sửa code.

## Tính năng

- Quạt cây và quạt trần, từ 2 đến 12 số
- Ba kiểu remote: mỗi số một nút, hai nút tăng/giảm, một nút xoay vòng
- Bật/tắt riêng từng chức năng:

| Loại quạt | Chức năng |
|---|---|
| Cả hai | Nút Bật, nút Tắt, nút Bật/tắt chung, gió tự nhiên, gió thoảng, hẹn giờ tắt |
| Quạt cây | Tuốc năng (quay trái phải) |
| Quạt trần | Gió thuận, gió ngược, đảo chiều một nút, đèn |

- Mã lệnh: dán mã Broadlink (base64 hoặc hex), học trực tiếp từ remote, hoặc dùng lại lệnh đã học
- Công tắc nguồn: tự cấp điện trước khi gửi lệnh
- Cảm biến công suất: suy ra số quạt từ số W

## Hình ảnh

<table>
<tr><th>Điều khiển quạt</th><th>Trang thiết bị và hẹn giờ tắt</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/fan-card.png" alt="Điều khiển quạt" width="280"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/device.png" alt="Trang thiết bị và hẹn giờ tắt" width="520"></td>
</tr>
</table>

<table>
<tr><th>Chọn quạt và bộ phát</th><th>Kiểu remote và chức năng</th><th>Gán mã cho nút</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-2-fan.png" alt="Chọn quạt và bộ phát" width="260"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-3-features.png" alt="Kiểu remote và chức năng" width="260"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-fan-remote/main/images/setup-4-codes.png" alt="Gán mã cho nút" width="260"></td>
</tr>
</table>

## Yêu cầu

- Home Assistant 2026.10 trở lên
- Broadlink đã thêm vào Home Assistant. Remote RF cần dòng Pro (RM Pro, RM4 Pro).

## Cài đặt

**HACS:** ⋮ → Custom repositories → thêm `https://github.com/haigaru/ha-smart-fan-remote`, loại **Integration** → tải về → khởi động lại Home Assistant.

**Thủ công:** chép `custom_components/smart_fan_remote` vào thư mục `custom_components` của Home Assistant rồi khởi động lại.

Sau đó vào **Cài đặt → Thiết bị & dịch vụ → Thêm tích hợp → Smart Fan Remote**. Ở trang **Gán mã cho nút**, dán mã cho từng nút hoặc bật **Học từ remote** ngay dưới ô để học luôn. Mã học xong tự điền vào ô, kể cả mã đã có sẵn trong Broadlink. Có thể làm sau trong **Cấu hình**.

## Học lệnh từ remote

Bật **Học từ remote** ở những nút cần học rồi bấm Gửi. Khi được nhắc, bấm mỗi nút **một lần**. Remote RF mặc định bắt ở 433.92 MHz nên không phải dò tần số. Nếu không nhận được sóng, đổi sang 315 ở **Sửa thông số**.

## Dùng lại lệnh đã học

Ở ô **Bộ mã đã học**, chọn tên `device` đã dùng khi học. Các lệnh cần có tên như sau:

| Nút | Tên lệnh | Nút | Tên lệnh |
|---|---|---|---|
| Số 1, 2, 3... | `toc_do_1`, `toc_do_2`... | Gió tự nhiên | `tu_nhien` |
| Tăng / giảm | `tang` / `giam` | Gió thoảng | `gio_thoang` |
| Xoay vòng | `toc_do` | Tuốc năng | `tuoc_nang` |
| Bật / tắt | `bat` / `tat` | Gió thuận / ngược | `thuan` / `nguoc` |
| Bật/tắt chung | `nguon` | Đảo chiều một nút | `dao_chieu` |
| Đèn | `den` | | |

## Đo số quạt bằng công suất

1. Cắm quạt vào ổ đo điện và chọn cảm biến W của ổ đó. Nếu công suất chỉ là thuộc tính của công tắc (như `load_power`), chọn chính công tắc rồi chọn thuộc tính ở trang sau.
2. Bật từng số, chờ khoảng 1 phút rồi ghi số W.
3. Đặt **Thời gian chờ ổn định** dài hơn chu kỳ gửi số liệu của ổ cắm.

HA chọn số có mức W gần nhất. Khi quạt chạy gió tự nhiên hoặc gió thoảng, công suất lên xuống liên tục nên chỉ nhận biết được bật hay tắt.

Nhờ vậy khi có người bấm remote tay, HA tự nhảy về đúng số. Các số chênh không quá 3 W thì không phân biệt được: HA giữ số đang hiện, và chỉ nhảy khi công suất sang mức khác. Để trống tất cả các số nếu chỉ muốn biết quạt bật hay tắt.

## Quạt tự tắt màn hình

Một số quạt tắt màn hình sau một lúc, và lần bấm đầu tiên chỉ làm sáng màn hình. Điền số giây vào ô **Màn hình quạt tự tắt sau**. Nếu đã quá thời gian đó kể từ lệnh trước, HA bấm thêm đúng một lần rồi mới gửi lệnh. Trong thời gian đó thì không bấm thêm.

## Sửa trạng thái bị lệch

Không có cảm biến công suất thì HA chỉ nhớ lệnh cuối cùng đã gửi. Nếu lệch, dùng action `smart_fan_remote.sync_state` để sửa trạng thái mà không phát lệnh:

```yaml
action: smart_fan_remote.sync_state
target:
  entity_id: fan.quat_phong_khach
data:
  is_on: true
  percentage: 67
```

## Giới hạn

- Chỉ hỗ trợ bộ phát Broadlink.
- Hãng và model chỉ là nhãn, không có sẵn bộ mã theo hãng hay model.
- Nút đèn không dùng chung được với cảm biến công suất, vì đèn làm sai số đo.

## Giấy phép

[MIT](LICENSE)
