package cn.rixu.journal;

import android.content.*;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;

public final class UpdateProvider extends ContentProvider {
    static final Uri URI = Uri.parse("content://cn.rixu.journal.updates/update.apk");
    private File file(Uri uri) {
        if (!URI.equals(uri)) throw new IllegalArgumentException();
        return new File(getContext().getCacheDir(),"update.apk");
    }
    public boolean onCreate() { return true; }
    public String getType(Uri uri) { return URI.equals(uri) ? "application/vnd.android.package-archive" : null; }
    public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(file(uri),ParcelFileDescriptor.MODE_READ_ONLY);
    }
    public MatrixCursor query(Uri uri,String[] fields,String s,String[] args,String sort) {
        File f = file(uri);
        if (fields == null) fields = new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
        MatrixCursor cursor = new MatrixCursor(fields);
        MatrixCursor.RowBuilder row = cursor.newRow();
        for (String col:fields) {
            if (OpenableColumns.DISPLAY_NAME.equals(col)) row.add(f.getName());
            else if (OpenableColumns.SIZE.equals(col)) row.add(f.length());
            else row.add(null);
        }
        return cursor;
    }
    public Uri insert(Uri u,ContentValues v) { throw new UnsupportedOperationException(); }
    public int update(Uri u,ContentValues v,String s,String[] a) { throw new UnsupportedOperationException(); }
    public int delete(Uri u,String s,String[] a) { throw new UnsupportedOperationException(); }
}
