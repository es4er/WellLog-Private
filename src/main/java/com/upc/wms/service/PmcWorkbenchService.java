package com.upc.wms.service;

import com.upc.wms.dto.PmcWorkbenchOverview;

public interface PmcWorkbenchService {

    PmcWorkbenchOverview getOverview();

    /** Business facts only; never invokes the exception suggestion model. */
    PmcWorkbenchOverview getEvidenceOverview();
}
