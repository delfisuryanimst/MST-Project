/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { QtyAtDatePopover } from "@sale_stock/widgets/qty_at_date_widget";

patch(QtyAtDatePopover.prototype, {
    setup() {
        super.setup();
        this.orm = useService("orm");
    },
    async openBookingForecast() {
        const productId = this.props.record.data.product_id[0];
        this.actionService.doAction(await this.orm.call("product.product", "action_x_booking_forecast", [[productId]]));
    },
});
