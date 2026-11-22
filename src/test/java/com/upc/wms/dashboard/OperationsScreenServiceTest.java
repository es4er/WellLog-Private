package com.upc.wms.dashboard;

import com.upc.wms.common.BusinessException;
import org.junit.jupiter.api.Test;
import java.math.BigDecimal;
import static org.junit.jupiter.api.Assertions.*;

class OperationsScreenServiceTest {
    @Test
    void emptyWarehouseHasZeroUtilizationInsteadOfAnInvalidNumber() {
        assertEquals(BigDecimal.ZERO, OperationsScreenService.percentage(0, 0));
    }

    @Test
    void utilizationUsesLocationCountsAndOneDecimalPlace() {
        assertEquals(new BigDecimal("21.2"), OperationsScreenService.percentage(70, 330));
    }

    @Test
    void onlySupportedPeriodsAndPositiveWarehouseIdsAreAccepted() {
        for (String range : new String[]{"latest", "7d", "30d"}) {
            assertDoesNotThrow(() -> OperationsScreenService.validateSelection(null, range));
            assertDoesNotThrow(() -> OperationsScreenService.validateSelection(1L, range));
        }
        assertThrows(BusinessException.class, () -> OperationsScreenService.validateSelection(-1L, "latest"));
        assertThrows(BusinessException.class, () -> OperationsScreenService.validateSelection(1L, "all"));
        assertThrows(BusinessException.class, () -> OperationsScreenService.validateSelection(1L, null));
    }
}
