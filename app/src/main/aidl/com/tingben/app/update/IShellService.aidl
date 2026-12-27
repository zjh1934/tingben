package com.tingben.app.update;

import android.os.ParcelFileDescriptor;

interface IShellService {
    String install(in ParcelFileDescriptor apk, long size) = 1;
    void destroy() = 16777114;
}
